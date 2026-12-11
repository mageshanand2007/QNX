"""CAN transmit workbench: one local instrument, two feeds, no cloud.

This is the *live* front end. It serves a single-page workbench over loopback
and talks to the run artifacts on disk:

``GET /``                       the workbench shell
``GET /api/state?kind=``        run lifecycle, artifact identities, run history
``GET /api/trace?kind=&offset=`` incremental trace bytes (never re-sent)
``GET /api/phases?kind=``       the guest driver phase sidecar

The page polls run state and appends only new trace bytes, so a long capture
does not get re-downloaded, a replaced trace is detected instead of silently
mixed, and the three states the brief insists on staying separate are shown
separately:

* **simulator lifecycle** - from the run manifest (running / complete / failed),
* **trace connection**   - is the trace file still growing, complete, replaced,
* **visualisation**      - following the live edge, or paused by the operator.

Feed it either the deterministic C model or the real QNX driver on the patched
QEMU SJA1000::

    python scripts/can_scope.py --source sim
    python scripts/can_scope.py --source qemu --live
    python scripts/can_scope.py --source qemu --live --icount-shift 7

A self-contained snapshot (no server, works from ``file://``) is written by
``python scripts/build_report.py --source sim|qemu``; ``--static`` here does
the same thing.

Everything that is displayed is produced by the shared ``Core`` data layer in
``scripts/scope_ui.py``. This module only moves bytes and decides freshness; it
never computes an experiment result of its own.
"""

from __future__ import annotations

import argparse
import http.server
import json
import platform
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:  # allow "python scripts/can_scope.py" from anywhere
    sys.path.insert(0, str(HERE))

import run_manifest as rm  # noqa: E402
from scope_ui import ANALYSER_JS, APP_CSS, CORE_JS, SECTIONS_JS, WORKBENCH_JS  # noqa: E402

DEFAULT_PORT = 8766
DEFAULT_HOST = "127.0.0.1"

SIM_TRACE = ROOT / rm.TRACE_PATHS["sim"]
QEMU_TRACE = ROOT / rm.TRACE_PATHS["qemu"]


# --------------------------------------------------------------------------
# Feeding the workbench
# --------------------------------------------------------------------------
def to_wsl_path(win_path: Path) -> str:
    s = win_path.resolve().as_posix()
    if len(s) >= 2 and s[1] == ":":
        return f"/mnt/{s[0].lower()}{s[2:]}"
    return s


def wsl(args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["wsl", "-d", "Ubuntu", "--", "bash", "-lc", args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        check=False,
    )


def run_sim_build() -> Dict[str, Any]:
    """Build and run the deterministic C scenario, then record a run manifest.

    The manifest is what lets the UI say "this run is complete" instead of
    guessing from a file timestamp. A failed build/run is recorded as a failed
    run, never as a successful one with missing data.
    """
    started_at = rm.utc_now()
    started = time.monotonic()
    cmd = ("make -C tests/sim sim_demo >/dev/null && "
           "mkdir -p build/sim && ./tests/sim/sim_demo build/sim/sim-trace.ndjson")
    if platform.system() == "Windows":
        if shutil.which("wsl") is None:
            raise SystemExit(
                "[WORKBENCH] ERROR: WSL not found. Install WSL2 + Ubuntu, or run on Linux.")
        proc = wsl(f"cd '{to_wsl_path(ROOT)}' && {cmd}")
    else:
        if shutil.which("make") is None or shutil.which("cc") is None:
            raise SystemExit("[WORKBENCH] ERROR: missing host C toolchain (make + cc).")
        proc = subprocess.run(["bash", "-lc", cmd], cwd=str(ROOT),
                              capture_output=True, text=True, check=False)
    duration = round(time.monotonic() - started, 3)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout or "")
        sys.stderr.write(proc.stderr or "")
        rm.write_sim_manifest(ROOT, SIM_TRACE, started_at, duration,
                              command=cmd.split(), error=f"sim_demo exit {proc.returncode}")
        raise SystemExit(f"[WORKBENCH] ERROR: sim_demo failed (exit {proc.returncode})")
    if not SIM_TRACE.exists():
        rm.write_sim_manifest(ROOT, SIM_TRACE, started_at, duration,
                              command=cmd.split(), error="trace file was not produced")
        raise SystemExit(f"[WORKBENCH] ERROR: {SIM_TRACE} was not produced")
    return rm.write_sim_manifest(ROOT, SIM_TRACE, started_at, duration,
                                 command=cmd.split())


def start_qemu_demo(quiet: bool = True, icount_shift: str = "auto") -> subprocess.Popen:
    cmd = [sys.executable, str(ROOT / "scripts" / "run_qemu_demo.py")]
    if quiet:
        cmd.append("--quiet")
    if icount_shift:
        cmd += ["--icount-shift", icount_shift]
    QEMU_TRACE.parent.mkdir(parents=True, exist_ok=True)
    log = open(ROOT / "build" / "qnx" / "workbench-console.log", "w",
               encoding="utf-8", errors="replace")
    return subprocess.Popen(cmd, cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT)


# --------------------------------------------------------------------------
# State (cheap to poll: cached on the artifact signature, not on a timer)
# --------------------------------------------------------------------------
_STATE_CACHE: Dict[str, Any] = {"sig": None, "at": 0.0, "value": None}


def _mtime(path: Path) -> Optional[int]:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def feed_signature(kind: str) -> Tuple[Any, ...]:
    """Everything that can change the answer, so a cached state cannot lie."""
    manifest_path = ROOT / rm.MANIFEST_PATHS[kind]
    trace_path = ROOT / rm.TRACE_PATHS[kind]
    phase_rel = rm.PHASE_PATHS.get(kind)
    det_dir = ROOT / rm.DETERMINISM_DIR
    return (
        str(ROOT.resolve()),
        kind,
        _mtime(manifest_path),
        _mtime(trace_path),
        None if phase_rel is None else _mtime(ROOT / phase_rel),
        _mtime(det_dir),
    )


def state_for(kind: str, *, max_age_s: float = 1.0) -> Dict[str, Any]:
    sig = feed_signature(kind)
    now = time.monotonic()
    if (_STATE_CACHE["value"] is not None and _STATE_CACHE["sig"] == sig
            and now - _STATE_CACHE["at"] < max_age_s):
        return _STATE_CACHE["value"]
    value = rm.collect_state(ROOT, kind)
    _STATE_CACHE.update(sig=sig, at=now, value=value)
    return value


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------
class WorkbenchHandler(http.server.BaseHTTPRequestHandler):
    server_version = "CANWorkbench/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # keep the console clean
        pass

    # ---- response helpers -------------------------------------------------
    def _send(self, code: int, body: bytes = b"",
              ctype: str = "text/plain; charset=utf-8",
              headers: Optional[Dict[str, str]] = None) -> None:
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, val in (headers or {}).items():
            self.send_header(key, val)
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj: Any, code: int = 200,
              headers: Optional[Dict[str, str]] = None) -> None:
        self._send(code, json.dumps(obj, separators=(",", ":")),
                   "application/json; charset=utf-8", headers)

    def _kind(self, query: Dict[str, List[str]]) -> str:
        default = getattr(self.server, "kind", "sim")
        kind = (query.get("kind") or [default])[0]
        return kind if kind in rm.KINDS else default

    # ---- routes -----------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        parts = urlsplit(self.path)
        path = parts.path
        query = parse_qs(parts.query)
        kind = self._kind(query)

        if path in ("/", "/index.html", "/workbench"):
            self._send(200, render_workbench(kind), "text/html; charset=utf-8")
            return
        if path == "/api/state":
            self._json(state_for(kind))
            return
        if path == "/api/trace":
            self._trace(kind, query)
            return
        if path == "/api/phases":
            self._phases(kind)
            return
        if path == "/favicon.ico":
            self._send(204)
            return
        self._send(404, "unknown route")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    # ---- trace bytes ------------------------------------------------------
    def _trace(self, kind: str, query: Dict[str, List[str]]) -> None:
        try:
            offset = int((query.get("offset") or ["0"])[0])
        except (TypeError, ValueError):
            self._json({"reason": "offset is not an integer"}, 400)
            return
        client_run = (query.get("run") or [None])[0]

        manifest = rm.read_manifest(ROOT / rm.MANIFEST_PATHS[kind])
        run_id = manifest.get("run_id") if manifest else None
        if client_run and run_id and client_run != run_id:
            self._json({"reason": "run identity changed", "run_id": run_id}, 409,
                       {"X-Run-Id": run_id})
            return

        trace_path = ROOT / rm.TRACE_PATHS[kind]
        try:
            size = trace_path.stat().st_size
        except OSError:
            size = 0
        if offset < 0 or offset > size:
            # The file shrank or was replaced: the client must restart at 0.
            self._json({"reason": "offset outside the trace", "size": size,
                        "run_id": run_id}, 409,
                       {"X-Run-Id": run_id or "", "X-Size": str(size)})
            return
        data = b""
        if size > offset:
            try:
                with trace_path.open("rb") as fh:
                    fh.seek(offset)
                    data = fh.read()
            except OSError:
                data = b""
        self._send(200, data, "application/x-ndjson; charset=utf-8", {
            "X-Offset": str(offset + len(data)),
            "X-Run-Id": run_id or "",
            "X-Size": str(size),
        })

    # ---- phase sidecar ----------------------------------------------------
    def _phases(self, kind: str) -> None:
        rel = rm.PHASE_PATHS.get(kind)
        if rel is None:
            self._json({"reason": "this feed has no guest phase report"}, 404)
            return
        path = ROOT / rel
        try:
            raw = path.read_bytes()
        except OSError:
            self._json({"reason": "the phase sidecar is not present",
                        "path": rel.as_posix()}, 404)
            return
        run_id = ""
        try:
            payload = json.loads(raw.decode("utf-8"))
            if isinstance(payload, dict):
                run_id = str(payload.get("run_id") or "")
        except (UnicodeDecodeError, ValueError):
            pass
        self._send(200, raw, "application/json; charset=utf-8",
                   {"X-Run-Id": run_id})


class WorkbenchServer(http.server.ThreadingHTTPServer):
    """Threaded loopback server that swallows clients hanging up mid-poll."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: Tuple[str, int], kind: str = "sim"):
        self.kind = kind if kind in rm.KINDS else "sim"
        super().__init__(address, WorkbenchHandler)

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def make_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                kind: str = "sim") -> WorkbenchServer:
    return WorkbenchServer((host, port), kind)


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------
NAV_ICONS = {
    "overview": '<rect x="2.5" y="2.5" width="4.5" height="4.5" rx="1"/>'
                '<rect x="9" y="2.5" width="4.5" height="4.5" rx="1"/>'
                '<rect x="2.5" y="9" width="4.5" height="4.5" rx="1"/>'
                '<rect x="9" y="9" width="4.5" height="4.5" rx="1"/>',
    "bus": '<path d="M1.5 9h2l1.5-5 2 10 2-7 1.5 2h3.5"/>',
    "registers": '<path d="M2 4h12M2 8h12M2 12h8"/>',
    "policies": '<path d="M2 5h8M7 2.5 9.5 5 7 7.5M14 11H6M9 8.5 6.5 11 9 13.5"/>',
    "abort": '<path d="M8 2.2 13 4v4c0 3-2.2 5-5 5.8C5.2 13 3 11 3 8V4z"/>'
             '<path d="M5.7 8.1 7.4 9.8l3-3.4"/>',
    "history": '<circle cx="8" cy="8" r="5.6"/><path d="M8 4.8V8l2.3 1.4"/>',
}


def _nav_item(section: str, label: str, count_id: str = "", active: bool = False) -> str:
    icon = NAV_ICONS.get(section, "")
    count = f'<span class="cnt" id="{count_id}">&ndash;</span>' if count_id else ""
    cls = " on" if active else ""
    return (f'<button data-sec="{section}" class="{cls.strip()}">'
            f'<span class="ico"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" '
            f'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">{icon}</svg></span>'
            f'<span class="txt">{label}</span>{count}</button>')


WORKBENCH_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CAN transmit workbench</title>
<style>__CSS__</style>
</head>
<body>
<div class="app">
  <aside class="side">
    <div class="brand"><b>CAN TRANSMIT</b><span>local workbench</span></div>
    <nav class="nav">
      <div class="grp">Capture</div>
      __NAV__
    </nav>
    <div class="side-foot">
      <div class="row"><b>Run</b></div>
      <div class="rid" id="footRun">&ndash;</div>
      <div class="row"><b>Trace</b><span id="footTrace">&ndash;</span></div>
      <div class="row"><b>Digest</b><span class="mono" id="footDigest">&ndash;</span></div>
      <div class="row"><b>Updated</b><span id="footAge">&ndash;</span></div>
    </div>
  </aside>
  <main class="main">
    <header class="top">
      <div class="tt">
        <h1>CAN transmit workbench</h1>
        <div class="sub" id="runSub">connecting to the local feed&hellip;</div>
      </div>
      <div class="right">
        <span class="pill" id="pillNet"><span class="dot"></span>link</span>
        <span id="pillSim"></span>
        <span id="pillTrace"></span>
        <span id="pillView"></span>
        <span class="sep"></span>
        <button class="btn" id="btnHold">Pause view</button>
        <button class="btn" id="btnReload">Reload</button>
      </div>
    </header>
    <div id="banners" style="flex:0 0 auto;padding:10px 20px 0"></div>
    <section class="sec on" id="sec-overview"></section>
    <section class="sec" id="sec-bus"></section>
    <section class="sec" id="sec-registers"></section>
    <section class="sec" id="sec-policies"></section>
    <section class="sec" id="sec-abort"></section>
    <section class="sec" id="sec-history"></section>
  </main>
</div>
<script>__CORE__</script>
<script>__ANALYSER__</script>
<script>__SECTIONS__</script>
<script>__BOOT__</script>
</body>
</html>
"""


def render_workbench(kind: str) -> str:
    nav = "\n      ".join([
        _nav_item("overview", "Run overview", "navFrames", True),
        _nav_item("bus", "Bus analyser"),
        _nav_item("registers", "Registers"),
        _nav_item("policies", "Driver policies"),
        _nav_item("abort", "Abort &amp; checks", "navChecks"),
        _nav_item("history", "Run history"),
    ])
    phases_url = "/api/phases?kind=" + kind if rm.PHASE_PATHS.get(kind) else ""
    boot = (WORKBENCH_JS
            .replace("__KIND__", json.dumps(kind))
            .replace("__PHASES_URL__", json.dumps(phases_url)))
    return (WORKBENCH_HTML
            .replace("__CSS__", APP_CSS)
            .replace("__NAV__", nav)
            .replace("__CORE__", CORE_JS)
            .replace("__ANALYSER__", ANALYSER_JS)
            .replace("__SECTIONS__", SECTIONS_JS)
            .replace("__BOOT__", boot))


def write_static(kind: str) -> Path:
    """Write the standalone snapshot (same document as ``build_report.py``)."""
    import build_report  # local import keeps the server path dependency-free
    return build_report.write_report(ROOT, kind)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(
        description="Open the CAN transmit workbench on the C model or the QNX driver.")
    ap.add_argument("--source", choices=sorted(rm.KINDS), default="sim")
    ap.add_argument("--live", action="store_true",
                    help="qemu only: boot the guest and stream the trace as it runs")
    ap.add_argument("--static", action="store_true",
                    help="write a self-contained offline snapshot instead of serving")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--host", default=DEFAULT_HOST,
                    help="bind address (loopback by default; do not expose this server)")
    ap.add_argument("--icount-shift", default="7",
                    help="QEMU icount shift for --source qemu (7 = reproducible)")
    ap.add_argument("--no-open", action="store_true", help="do not launch a browser")
    args = ap.parse_args()

    if args.static:
        path = write_static(args.source)
        print(f"[WORKBENCH] snapshot written to {path}")
        if not args.no_open:
            webbrowser.open(path.resolve().as_uri())
        return 0

    if args.source == "sim":
        print("[WORKBENCH] building and running the deterministic C scenario ...")
        manifest = run_sim_build()
        print(f"[WORKBENCH] run {manifest['run_id']} complete")
    elif not args.live and not QEMU_TRACE.exists():
        raise SystemExit(
            f"[WORKBENCH] ERROR: {QEMU_TRACE} not found.\n"
            f"        Use --live to record a new run, or run scripts/run_qemu_demo.py.")

    qemu_proc: Optional[subprocess.Popen] = None
    if args.source == "qemu" and args.live:
        print("[WORKBENCH] starting QNX 8.0 on QEMU (the guest takes ~20 s to boot) ...")
        qemu_proc = start_qemu_demo(quiet=True, icount_shift=args.icount_shift)

    httpd = make_server(args.host, args.port, args.source)
    url = f"http://{args.host}:{httpd.server_address[1]}/"
    print(f"[WORKBENCH] instrument : {url}")
    print(f"[WORKBENCH] feed       : {args.source} "
          f"({rm.TRACE_PATHS[args.source].as_posix()})")
    print("[WORKBENCH] data source: artifacts on disk; nothing is fabricated.")
    print("[WORKBENCH] Ctrl+C here to stop the server.")
    if not args.no_open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[WORKBENCH] stopped")
    finally:
        httpd.server_close()
        if qemu_proc is not None and qemu_proc.poll() is None:
            qemu_proc.terminate()
        _STATE_CACHE["value"] = None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

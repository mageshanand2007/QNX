"""Launch the live QNX 8.0 + Timed QEMU SJA1000 CAN benchmark and summarize results."""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent


def to_wsl_path(win_path: Path) -> str:
    s = win_path.resolve().as_posix()
    if len(s) >= 2 and s[1] == ":":
        return f"/mnt/{s[0].lower()}{s[2:]}"
    return s


def ensure_ifs(rebuild: bool = False) -> Path:
    ifs = ROOT / "build" / "qnx" / "qnx-can.ifs"
    if ifs.exists() and not rebuild:
        return ifs
    print("[DEMO] Building QNX 8.0 driver, workload, and multiboot IFS...")
    cmd = (
        f'call C:\\QNX\\qnx800\\qnxsdp-env.bat >nul && '
        f'make -C "{ROOT / "guest"}" ifs'
    )
    res = subprocess.run(["cmd", "/c", cmd], check=False)
    if res.returncode != 0 or not ifs.exists():
        raise SystemExit(f"[ERROR] Failed to build {ifs} (exit={res.returncode})")
    return ifs


def available_display_backends() -> List[str]:
    """Display backend types this QEMU build actually supports (probed in WSL)."""
    try:
        res = subprocess.run(
            ["wsl", "-d", "Ubuntu", "--", "bash", "-lc",
             "qemu-system-x86_64 -display help 2>&1"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    backends: List[str] = []
    for line in res.stdout.splitlines():
        name = line.strip()
        if name and " " not in name:
            backends.append(name)
    return backends


def check_display_backend(display: str) -> None:
    """Fail with an actionable message instead of QEMU's cryptic one."""
    if display in ("none", "vnc"):
        return
    supported = available_display_backends()
    if display in supported:
        return
    raise SystemExit(
        f"[DEMO] ERROR: this QEMU build has no '{display}' display backend "
        f"(reported types: {', '.join(supported) or 'unknown'}).\n"
        f"       Use --display vnc, then connect any VNC viewer to "
        f"localhost:5901,\n"
        f"       or rebuild QEMU with --enable-gtk / --enable-sdl."
    )


def run_live_qemu(bitrate: int, bg_burst: int, timeout_s: int, stream: bool,
               record: str = "", replay: str = "", display: str = "none",
               icount_shift: str = "auto") -> List[str]:
    wsl_root = to_wsl_path(ROOT)
    trace_rel = "build/qnx/qemu-demo-bus.ndjson"
    rr = ""
    # QEMU parses this as an object property inside a shell command line, so the
    # file name must be quoted: the repository path contains a space.
    if record:
        rr = f",rr=record,rrfile={shlex.quote(record)}"
    elif replay:
        rr = f",rr=replay,rrfile={shlex.quote(replay)}"
    icount = f"-icount shift={icount_shift}{rr}"
    if display == "none":
        display_args = "-nographic"
    elif display == "vnc":
        # GPU-less guest: serial stays on stdio, the framebuffer is on :1.
        # Bind 0.0.0.0 so a Windows-side VNC viewer can reach it through
        # WSL2 localhost forwarding.
        display_args = "-display none -vnc 0.0.0.0:1 -serial mon:stdio"
    else:
        check_display_backend(display)
        display_args = f"-display {display} -serial mon:stdio"
    qemu_cmd = (
        f"cd '{wsl_root}' && "
        f"qemu-system-x86_64 -machine pc -cpu max -m 512M -smp 1 "
        f"{icount} {display_args} -no-reboot "
        f"-object can-bus,id=canbus0,bitrate={bitrate},bg-burst={bg_burst},trace-file={trace_rel} "
        f"-device kvaser_pci,canbus=canbus0 "
        f"-kernel build/qnx/qnx-can.ifs"
    )
    proc = subprocess.Popen(
        ["wsl", "-d", "Ubuntu", "--", "bash", "-lc", qemu_cmd],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    lines: List[str] = []
    deadline = time.monotonic() + timeout_s
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            clean = line.rstrip("\r\n")
            lines.append(clean)
            if stream:
                print(clean, flush=True)
            if "=== QNX_CAN_BENCH_DONE ===" in clean:
                break
            if time.monotonic() > deadline:
                print("[WARN] Timed out waiting for QNX_CAN_BENCH_DONE", file=sys.stderr)
                break
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
    return lines


def parse_results(lines: List[str]) -> Dict[str, Any]:
    phases: Dict[str, Dict[str, Any]] = {}
    current_phase = "ACTIVE"
    for line in lines:
        s = line.strip()
        if s.startswith("=== PHASE ") and s.endswith(" ==="):
            current_phase = s[len("=== PHASE ") : -len(" ===")]
            phases.setdefault(current_phase, {"tx_order": [], "urgent_lat_us": None})
            continue
        if not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            continue
        ev = obj.get("ev")
        ph = obj.get("policy", current_phase)
        if isinstance(ph, int):
            ph = {0: "FIFO", 1: "PRIO", 2: "PRIO_ABORT"}.get(ph, current_phase)
        phases.setdefault(ph, {"tx_order": [], "urgent_lat_us": None})
        if ev == "tx_done":
            cid = obj.get("id")
            phases[ph]["tx_order"].append(cid)
            if cid == 80:
                phases[ph]["urgent_lat_us"] = obj.get("lat_us")
        elif ev == "driver_stats":
            phases[ph]["driver_stats"] = obj
        elif ev == "summary":
            phases[ph]["summary"] = obj
    return phases


def write_html_report(phases: Dict[str, Any], bus_trace_path: Path, out_html: Path) -> None:
    rows = []
    for name in ["FIFO", "PRIO", "PRIO_ABORT"]:
        if name not in phases:
            continue
        p = phases[name]
        ds = p.get("driver_stats", {})
        sm = p.get("summary", {})
        order = ", ".join(f"0x{x:03X}" for x in p.get("tx_order", []))
        ulat = p.get("urgent_lat_us")
        ulat_str = f"{ulat:,} us" if isinstance(ulat, int) else "n/a"
        rows.append(
            f"<tr><td><strong>{name}</strong></td>"
            f"<td>{sm.get('tx_frames', ds.get('tx', 'n/a'))}/{ds.get('enqueued', 'n/a')}</td>"
            f"<td>{ulat_str}</td>"
            f"<td>{ds.get('abort_req', 0)} (ok={ds.get('abort_ok', 0)}, late={ds.get('abort_late', 0)})</td>"
            f"<td><code>{order}</code></td></tr>"
        )

    bus_events = 0
    if bus_trace_path.exists():
        bus_events = sum(1 for _ in bus_trace_path.open("r", encoding="utf-8", errors="replace"))

    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>QNX 8.0 + Timed QEMU SJA1000 Live Simulation Report</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem auto; max-width: 980px; color: #111; line-height: 1.5; }}
  h1 {{ margin-bottom: 0.25rem; }}
  .meta {{ color: #555; margin-bottom: 1.5rem; }}
  table {{ width: 100%; border-collapse: collapse; margin: 1rem 0; }}
  th, td {{ border: 1px solid #d0d7de; padding: 0.6rem 0.75rem; text-align: left; }}
  th {{ background: #f6f8fa; }}
  code {{ background: #f6f8fa; padding: 0.15rem 0.35rem; border-radius: 4px; font-size: 0.9em; }}
</style>
</head>
<body>
<h1>QNX 8.0 + Timed QEMU SJA1000 Live Simulation</h1>
<p class="meta">Guest: QNX Neutrino 8.0 x86_64 · Controller: QEMU 9.2.4 kvaser_pci (SJA1000 PeliCAN, IOAPIC IRQ 11) · Virtual Bus Trace Events: {bus_events}</p>
<table>
  <thead>
    <tr><th>Policy</th><th>TX / Enqueued</th><th>Urgent Frame (0x050) Latency</th><th>Hardware Aborts (CMR.AT)</th><th>Observed Wire TX Order</th></tr>
  </thead>
  <tbody>
    {''.join(rows)}
  </tbody>
</table>
</body>
</html>
"""
    out_html.write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run live QNX 8.0 + Timed QEMU CAN simulation.")
    parser.add_argument("--bitrate", type=int, default=20000, help="Virtual CAN bus bitrate in bps (default: 20000)")
    parser.add_argument("--bg-burst", type=int, default=6, help="Background contention frames (default: 6)")
    parser.add_argument("--timeout", type=int, default=25, help="Max wait seconds (default: 25)")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild QNX IFS before booting")
    parser.add_argument("--quiet", action="store_true", help="Suppress raw QEMU serial boot log")
    parser.add_argument("--record", default="", help="QEMU replay record file (WSL path) for deterministic capture")
    parser.add_argument("--replay", default="", help="QEMU replay file to replay for bit-identical run")
    parser.add_argument("--display", choices=["none", "gtk", "sdl", "vnc"], default="none",
                        help="Show the QNX guest visually: VNC on localhost:5901 (works with "
                             "the stock QEMU build), or a gtk/sdl window if QEMU was built "
                             "with that backend")
    parser.add_argument("--icount-shift", default="auto",
                        help="QEMU icount shift: 'auto' (host speed dependent) or a fixed "
                             "integer such as 7 for instruction-deterministic campaigns")
    parser.add_argument("--save-console", action="store_true",
                        help="Store the raw serial console in build/qnx/demo-console.log")
    args = parser.parse_args()

    check_display_backend(args.display)
    ensure_ifs(rebuild=args.rebuild)
    print(f"[DEMO] Booting QNX 8.0 on QEMU (bitrate={args.bitrate} bps, bg-burst={args.bg_burst})...")
    if args.display == "vnc":
        print("[DEMO] VNC server on localhost:5901 - connect with any VNC viewer "
              "(monitor stays in this terminal; Ctrl+A then X to quit).")
    elif args.display in ("gtk", "sdl"):
        print(f"[DEMO] Opening a QEMU {args.display} window (requires WSLg or a local X display).")
    lines = run_live_qemu(args.bitrate, args.bg_burst, args.timeout, stream=not args.quiet,
                          record=args.record, replay=args.replay, display=args.display,
                          icount_shift=args.icount_shift)
    if args.save_console:
        console_path = ROOT / "build" / "qnx" / "demo-console.log"
        console_path.write_text("\n".join(lines), encoding="utf-8", errors="replace")
        print(f"[DEMO] Serial console saved to: {console_path}")
    phases = parse_results(lines)

    print("\n=== QNX 8.0 Paired CAN Policy Comparison ===")
    print(f"{'Policy':<12} {'TX':<7} {'Urgent(0x050)':<15} {'CMR.AT Aborts':<22} {'TX Order'}")
    print("-" * 88)
    for name in ["FIFO", "PRIO", "PRIO_ABORT"]:
        if name not in phases:
            continue
        p = phases[name]
        ds = p.get("driver_stats", {})
        sm = p.get("summary", {})
        tx_str = f"{sm.get('tx_frames', ds.get('tx', '?'))}/{ds.get('enqueued', '?')}"
        ulat = p.get("urgent_lat_us")
        ulat_str = f"{ulat:,} us" if isinstance(ulat, int) else "n/a"
        ab_str = f"req={ds.get('abort_req', 0)} ok={ds.get('abort_ok', 0)} late={ds.get('abort_late', 0)}"
        order_str = " -> ".join(f"0x{x:03X}" for x in p.get("tx_order", []))
        print(f"{name:<12} {tx_str:<7} {ulat_str:<15} {ab_str:<22} {order_str}")

    report_path = ROOT / "build" / "qnx" / "demo-report.html"
    write_html_report(phases, ROOT / "build" / "qnx" / "qemu-demo-bus.ndjson", report_path)
    # Sidecar so the bus analyser can show the real driver policy results
    # (FIFO / PRIO / PRIO_ABORT) next to the wire, without inventing timestamps.
    phases_path = ROOT / "build" / "qnx" / "qemu-demo-phases.json"
    phases_path.write_text(
        json.dumps({"bitrate": args.bitrate, "phases": phases}, indent=2),
        encoding="utf-8",
    )
    print(f"\n[DEMO] HTML report saved to: {report_path}")
    print(f"[DEMO] Driver phase data: {phases_path}")
    print(f"[DEMO] Virtual-clock CAN bus trace: {ROOT / 'build' / 'qnx' / 'qemu-demo-bus.ndjson'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

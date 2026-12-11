"""Run manifests and artifact discovery for the CAN workbench and report.

A run manifest is the machine-readable record of *one* execution of the
simulation or the QNX/QEMU demo. It exists so the UI never has to guess:

* which lifecycle state the simulator is in (started / running / complete /
  failed),
* which trace and phase files belong to that execution (``run_id``),
* whether the bytes currently on disk are still the bytes that were recorded
  (SHA-256 of the artifact at completion).

Everything here reads or writes real files under ``build/``. Nothing is
synthesised when a value is missing: a missing artifact is reported as
``None`` so the presentation layer can print ``Not available``.

This module is import-safe and side-effect free. The launchers
(``run_qemu_demo.py``, ``can_scope.py``) write manifests; the server and the
report read them through :func:`collect_state`.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import platform
import secrets
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

SCHEMA = 1

TRACE_PATHS = {
    "sim": Path("build") / "sim" / "sim-trace.ndjson",
    "qemu": Path("build") / "qnx" / "qemu-demo-bus.ndjson",
}
PHASE_PATHS = {
    "sim": None,
    "qemu": Path("build") / "qnx" / "qemu-demo-phases.json",
}
MANIFEST_PATHS = {
    "sim": Path("build") / "sim" / "run.json",
    "qemu": Path("build") / "qnx" / "run.json",
}
DETERMINISM_DIR = Path("build") / "qnx" / "determinism"

KINDS = ("sim", "qemu")


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def new_run_id(kind: str) -> str:
    """Unique, human-sortable run identity (UTC + random suffix)."""
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{kind}-{stamp}-{secrets.token_hex(3)}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def count_lines(path: Path) -> int:
    try:
        with path.open("rb") as fh:
            return sum(1 for line in fh if line.strip())
    except OSError:
        return 0


def artifact(root: Path, rel: Optional[Path], *, hash_bytes: int = 8 * 1024 * 1024) -> Optional[Dict[str, Any]]:
    """Describe an artifact without inventing fields for a missing file.

    The digest is only computed for files up to ``hash_bytes`` (this project's
    traces are tens of kilobytes; the cap keeps a runaway file from stalling a
    polling HTTP request).
    """
    if rel is None:
        return None
    path = root / rel
    if not path.exists():
        return {"path": rel.as_posix(), "exists": False, "bytes": None,
                "mtime": None, "sha256": None, "lines": None}
    stat = path.stat()
    info: Dict[str, Any] = {
        "path": rel.as_posix(),
        "exists": True,
        "bytes": stat.st_size,
        "mtime": stat.st_mtime,
        "sha256": None,
        "lines": count_lines(path),
    }
    if stat.st_size <= hash_bytes:
        info["sha256"] = sha256_file(path)
    return info


def write_manifest(path: Path, manifest: Dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(manifest, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def read_manifest(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def base_manifest(kind: str, *, run_id: str, status: str, lifecycle: str,
                  command: Optional[Iterable[str]] = None,
                  config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "kind": kind,
        "run_id": run_id,
        "status": status,
        "lifecycle": lifecycle,
        "started_at": utc_now(),
        "finished_at": None,
        "duration_s": None,
        "command": list(command or []),
        "config": dict(config or {}),
        "artifacts": {},
        "host": {
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "machine": platform.machine(),
        },
        "error": None,
        "notes": [],
    }


def complete_manifest(root: Path, manifest: Dict[str, Any], kind: str,
                      *, duration_s: Optional[float] = None,
                      notes: Optional[List[str]] = None) -> Dict[str, Any]:
    manifest["status"] = "complete"
    manifest["lifecycle"] = "complete"
    manifest["finished_at"] = utc_now()
    if duration_s is not None:
        manifest["duration_s"] = round(float(duration_s), 3)
    trace_rel = TRACE_PATHS[kind]
    phase_rel = PHASE_PATHS.get(kind)
    manifest["artifacts"] = {
        "trace": artifact(root, trace_rel),
        "phases": artifact(root, phase_rel),
    }
    if notes:
        manifest["notes"] = list(manifest.get("notes") or []) + list(notes)
    return manifest


def fail_manifest(manifest: Dict[str, Any], error: str, *, duration_s: Optional[float] = None) -> Dict[str, Any]:
    manifest["status"] = "failed"
    manifest["lifecycle"] = "failed"
    manifest["finished_at"] = utc_now()
    if duration_s is not None:
        manifest["duration_s"] = round(float(duration_s), 3)
    manifest["error"] = error
    return manifest


def _phase_run_id(phase_rel: Optional[Path], root: Path) -> Optional[str]:
    if phase_rel is None:
        return None
    path = root / phase_rel
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    run_id = data.get("run_id")
    return run_id if isinstance(run_id, str) else None


def discover_runs(root: Path) -> List[Dict[str, Any]]:
    """Every manifest on disk, newest first. Used by the Run history section."""
    out: List[Dict[str, Any]] = []
    seen = set()
    for kind, rel in MANIFEST_PATHS.items():
        path = root / rel
        m = read_manifest(path)
        if m is not None:
            seen.add(rel.as_posix())
            out.append({"kind": kind, "manifest_path": rel.as_posix(), "manifest": m})
    # Any additional manifests (e.g. archived campaigns) are surfaced honestly.
    for path in sorted(root.glob("build/**/run*.json")):
        rel = path.relative_to(root)
        if rel.as_posix() in seen:
            continue
        m = read_manifest(path)
        if m is not None and "run_id" in m:
            out.append({"kind": str(m.get("kind", "unknown")),
                        "manifest_path": rel.as_posix(), "manifest": m})
    out.sort(key=lambda item: str(item["manifest"].get("started_at") or ""), reverse=True)
    return out


def _load_rows(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return rows
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _max_drift(a: List[Dict[str, Any]], b: List[Dict[str, Any]]) -> Optional[int]:
    ta = [r for r in a if isinstance(r.get("t_ns"), int)]
    tb = [r for r in b if isinstance(r.get("t_ns"), int)]
    if not ta or not tb:
        return None
    base_a, base_b = ta[0]["t_ns"], tb[0]["t_ns"]
    drift = 0
    for x, y in zip(ta, tb):
        drift = max(drift, abs((x["t_ns"] - base_a) - (y["t_ns"] - base_b)))
    return drift


def determinism_report(root: Path) -> Dict[str, Any]:
    """Summarise the last determinism campaign from the files it left behind.

    If no campaign artifacts exist this returns ``available: False`` with an
    explicit instruction; it never reports a pass that was not measured.
    """
    directory = root / DETERMINISM_DIR
    files = sorted(directory.glob("run*.ndjson")) if directory.exists() else []
    if len(files) < 2:
        return {
            "available": False,
            "reason": "no determinism campaign artifacts on disk "
                      "(run scripts/check_determinism.py --mode replay)",
            "files": [],
        }
    rows = [_load_rows(p) for p in files]
    digests = [sha256_file(p) for p in files]
    events = [sum(1 for r in rr if isinstance(r.get("t_ns"), int)) for rr in rows]
    sequences = [[(r.get("ev"), r.get("node"), r.get("id"), r.get("dlc")) for r in rr] for rr in rows]
    orders = [[r.get("id") for r in rr if r.get("ev") == "tx_done" and r.get("node") == "dut"] for rr in rows]
    exact = all(d == digests[0] for d in digests)
    seq_equal = all(s == sequences[0] for s in sequences)
    order_equal = all(o == orders[0] for o in orders)
    drift = None
    for rr in rows[1:]:
        d = _max_drift(rows[0], rr)
        if d is not None:
            drift = max(drift or 0, d)
    return {
        "available": True,
        "files": [
            {"name": p.name, "bytes": p.stat().st_size, "sha256": d,
             "events": e, "path": p.relative_to(root).as_posix()}
            for p, d, e in zip(files, digests, events)
        ],
        "exact_bytes_equal": exact,
        "event_sequence_equal": seq_equal,
        "dut_tx_order_equal": order_equal,
        "max_drift_ns": drift,
        "dut_tx_order": orders[0] if orders else [],
        "mode_hint": "replay" if exact else "cold (timestamps drift with host load)",
    }


def collect_state(root: Path, kind: str) -> Dict[str, Any]:
    """Everything the UI needs to describe the current feed, without guessing."""
    kind = kind if kind in KINDS else "sim"
    manifest_path = root / MANIFEST_PATHS[kind]
    manifest = read_manifest(manifest_path)

    trace = artifact(root, TRACE_PATHS[kind])
    phases = artifact(root, PHASE_PATHS.get(kind))

    trace_fresh = False
    trace_age_s = None
    if trace and trace.get("exists"):
        trace_age_s = round(max(0.0, time.time() - float(trace["mtime"])), 2)
        trace_fresh = trace_age_s < 5.0

    recorded = None
    if manifest:
        artifacts = manifest.get("artifacts") or {}
        recorded = (artifacts.get("trace") or {}).get("sha256")

    stale = bool(recorded and trace and trace.get("sha256") and recorded != trace["sha256"])
    phases_run_id = _phase_run_id(PHASE_PATHS.get(kind), root)

    return {
        "kind": kind,
        "server_time": utc_now(),
        "manifest_path": MANIFEST_PATHS[kind].as_posix(),
        "manifest": manifest,
        "trace": trace,
        "phases": phases,
        "phases_run_id": phases_run_id,
        "trace_fresh": trace_fresh,
        "trace_age_s": trace_age_s,
        "trace_matches_manifest": (None if not recorded or not trace or not trace.get("sha256")
                                   else not stale),
        "stale": stale,
        "runs": discover_runs(root),
        "determinism": determinism_report(root),
    }


def write_sim_manifest(root: Path, trace_path: Path, started_at: str,
                       duration_s: float, command: Optional[Iterable[str]] = None,
                       error: Optional[str] = None) -> Dict[str, Any]:
    """Manifest for one deterministic ``sim_demo`` execution."""
    run_id = new_run_id("sim")
    m = base_manifest("sim", run_id=run_id, status="complete",
                      lifecycle="complete" if error is None else "failed",
                      command=command, config={})
    m["started_at"] = started_at
    meta: Dict[str, Any] = {}
    summary: Dict[str, Any] = {}
    if trace_path.exists():
        for row in _load_rows(trace_path):
            if row.get("ev") == "meta" and not meta:
                meta = row
            if row.get("ev") == "summary":
                summary = row
    m["config"] = {
        "bitrate_bps": meta.get("bitrate_bps"),
        "bit_time_ns": meta.get("bit_time_ns"),
        "clock_hz": meta.get("clock_hz"),
        "deterministic": True,
        "scenario": "tests/sim/sim_demo.c",
    }
    m["summary"] = summary or None
    if error:
        m["error"] = error
        m["finished_at"] = utc_now()
        m["artifacts"] = {"trace": artifact(root, TRACE_PATHS["sim"]), "phases": None}
    else:
        complete_manifest(root, m, "sim", duration_s=duration_s)
    write_manifest(root / MANIFEST_PATHS["sim"], m)
    return m

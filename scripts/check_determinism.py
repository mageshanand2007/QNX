"""Quantify run-to-run determinism of the live QNX + QEMU CAN demo.

TOOLS_AND_TECHNOLOGIES.md section 5.3 / gate G3 asks for identical canonical
trace bytes, and requires mismatches to be reported rather than hidden. Three
criteria are always reported:

  1. exact bytes      - strict G3 criterion (SHA-256)
  2. event sequence   - same (event, node, can_id, dlc) order
  3. DUT TX order     - same wire order for the driver's own frames

Two modes:

  --mode cold    two independent cold boots (default). Timestamps drift with
                 host load, so exact bytes normally FAIL here.
  --mode replay  boot 1 records a QEMU replay log, boot 2 replays it. This is
                 the canonical-artifact mode: it should be byte-identical.

Usage:
    python scripts/check_determinism.py --runs 2 --icount-shift 7
    python scripts/check_determinism.py --mode replay --icount-shift 7
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
TRACE = ROOT / "build" / "qnx" / "qemu-demo-bus.ndjson"
OUT_DIR = ROOT / "build" / "qnx" / "determinism"

sys.path.insert(0, str(ROOT / "scripts"))
from run_qemu_demo import to_wsl_path  # noqa: E402  (script import, no side effects)


def load(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def sequence(rows: List[Dict[str, Any]]) -> List[Tuple[Any, ...]]:
    return [(r.get("ev"), r.get("node"), r.get("id"), r.get("dlc")) for r in rows]


def dut_order(rows: List[Dict[str, Any]]) -> List[int]:
    return [r.get("id") for r in rows
            if r.get("ev") == "tx_done" and r.get("node") == "dut"]


def max_drift(a: List[Dict[str, Any]], b: List[Dict[str, Any]]) -> int:
    """Largest absolute timestamp difference once both traces start at zero.

    The first row is a meta record without t_ns, so only timestamped rows
    participate and alignment uses the first real event.
    """
    ta = [r for r in a if isinstance(r.get("t_ns"), int)]
    tb = [r for r in b if isinstance(r.get("t_ns"), int)]
    base_a = ta[0]["t_ns"] if ta else 0
    base_b = tb[0]["t_ns"] if tb else 0
    drift = 0
    for x, y in zip(ta, tb):
        drift = max(drift, abs((x["t_ns"] - base_a) - (y["t_ns"] - base_b)))
    return drift


def main() -> int:
    parser = argparse.ArgumentParser(description="Check independent-run determinism.")
    parser.add_argument("--runs", type=int, default=2, help="Number of independent boots (default 2)")
    parser.add_argument("--icount-shift", default="7",
                        help="Fixed icount shift for the campaign (default 7; 'auto' is host dependent)")
    parser.add_argument("--bitrate", type=int, default=20000)
    parser.add_argument("--bg-burst", type=int, default=6)
    parser.add_argument("--timeout", type=int, default=150,
                        help="Per-boot timeout in seconds (recording needs headroom)")
    parser.add_argument("--mode", choices=("cold", "replay"), default="cold",
                        help="cold: independent boots; replay: record then replay for a "
                             "byte-identical canonical trace")
    args = parser.parse_args()

    if args.runs < 2:
        raise SystemExit("[DET] ERROR: need at least 2 runs")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    traces: List[Path] = []
    rr_file = OUT_DIR / "replay.log"

    for i in range(1, args.runs + 1):
        print(f"[DET] {'Independent boot' if args.mode == 'cold' else 'Run'} "
              f"{i}/{args.runs} ...", flush=True)
        cmd = [
            sys.executable, str(ROOT / "scripts" / "run_qemu_demo.py"),
            "--quiet", "--icount-shift", args.icount_shift,
            "--bitrate", str(args.bitrate), "--bg-burst", str(args.bg_burst),
            "--timeout", str(args.timeout),
        ]
        if args.mode == "replay":
            if i == 1:
                cmd += ["--record", to_wsl_path(rr_file)]
            else:
                if not rr_file.exists():
                    raise SystemExit("[DET] ERROR: replay log was not recorded")
                cmd += ["--replay", to_wsl_path(rr_file)]
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
        if proc.returncode != 0:
            sys.stderr.write(proc.stdout)
            sys.stderr.write(proc.stderr)
            raise SystemExit(f"[DET] ERROR: demo run {i} failed (exit {proc.returncode})")
        if not TRACE.exists():
            raise SystemExit(f"[DET] ERROR: {TRACE} was not produced")
        dst = OUT_DIR / f"run{i}.ndjson"
        shutil.copyfile(TRACE, dst)
        traces.append(dst)

    loaded = [load(p) for p in traces]
    hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in traces]
    seqs = [sequence(rows) for rows in loaded]
    orders = [dut_order(rows) for rows in loaded]

    print("\n=== Determinism report ===")
    print(f"  mode: {args.mode}")
    for i, (path, digest, rows) in enumerate(zip(traces, hashes, loaded), start=1):
        n_events = sum(1 for r in rows if isinstance(r.get("t_ns"), int))
        print(f"  run {i}: {n_events:>3} events  sha256={digest[:16]}...  {path.name}")

    exact = all(h == hashes[0] for h in hashes)
    sequence_equal = all(s == seqs[0] for s in seqs)
    order_equal = all(o == orders[0] for o in orders)
    drift = max(max_drift(loaded[0], rows) for rows in loaded[1:])

    label = "record -> replay" if args.mode == "replay" else "independent boots"
    print(f"\n  1. exact bytes equal     : {'PASS' if exact else 'FAIL'}  (strict G3, {label})")
    print(f"  2. event sequence equal  : {'PASS' if sequence_equal else 'FAIL'}")
    print(f"  3. DUT TX order equal    : {'PASS' if order_equal else 'FAIL'}")
    print(f"  max timestamp drift      : {drift} ns (after aligning first event)")

    if exact:
        print("\n  The canonical trace is byte-identical: publishable as the G3 artifact.")
    elif sequence_equal:
        print(
            "\n  Note: the event sequence is stable but absolute virtual timestamps "
            "still move slightly\n        between cold boots, so byte-identical "
            "canonical traces are not achieved in cold-boot\n        mode. Use "
            "--mode replay for the byte-identical canonical artifact."
        )
    if order_equal:
        print(f"  DUT wire order           : "
              + " -> ".join(f"0x{x:03X}" for x in orders[0]))

    return 0 if (sequence_equal and order_equal and (exact or args.mode == "cold")) else 1


if __name__ == "__main__":
    raise SystemExit(main())

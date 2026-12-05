"""Convert a QEMU bus NDJSON trace to canonical form and run oracle + verdict.

Usage:
    python scripts/run_qemu_oracle.py [path/to/qemu-demo-bus.ndjson] [--split-phases]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from host.qemu_trace import qemu_trace_to_canonical, split_phases
from host.oracle import replay_trace
from host.schema import parse_ndjson_trace, trace_to_ndjson, sha256_bytes
from host.verdict import VerdictStatus, evaluate_verdict
from refmodel.simulator import Policy

from refmodel.simulator import Policy as _P
PHASE_POLICY_NAMES = ["FIFO", "PRIO", "PRIO_ABORT"]
PHASE_POLICY_MAP = {"FIFO": _P.FIFO, "PRIO": _P.PRIO, "PRIO_ABORT": _P.PRIO_ABORT}


def run_one(ndjson_text: str, policy_name: str) -> int:
    canonical = qemu_trace_to_canonical(ndjson_text)
    print(f"  converted {sum(1 for _ in ndjson_text.splitlines())} QEMU events -> {len(canonical)} canonical records")
    ndjson = trace_to_ndjson(canonical)
    parsed = parse_ndjson_trace(ndjson)
    digest = sha256_bytes(ndjson.encode("utf-8"))
    print(f"  canonical SHA-256: {digest}")
    replay = replay_trace(parsed)
    policy = PHASE_POLICY_MAP[policy_name]
    verdict = evaluate_verdict(policy, replay, evidence_source="QNX_QEMU_CAMPAIGN")
    print(f"  [{policy_name}] verdict={verdict.status.value} valid={replay.valid} errors={len(replay.errors)} "
          f"aborts={replay.total_aborts_issued}(clean={replay.total_aborts_clean},late={replay.total_aborts_late}) "
          f"arb_lost={replay.total_arb_losses} urgent_resp_ns={replay.dut_urgent_response_ns}")
    if replay.errors:
        for e in replay.errors[:5]:
            print(f"    ERROR: {e}")
    return 0 if verdict.status != VerdictStatus.INVALID else 2


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("trace", nargs="?", default=str(ROOT / "build" / "qnx" / "qemu-demo-bus.ndjson"))
    ap.add_argument("--split-phases", action="store_true")
    args = ap.parse_args()

    trace_path = Path(args.trace)
    if not trace_path.exists():
        print(f"[ORACLE] Trace not found: {trace_path}", file=sys.stderr)
        return 1
    qemu_ndjson = trace_path.read_text(encoding="utf-8")

    if args.split_phases:
        phases = split_phases(qemu_ndjson, 3)
        print(f"[ORACLE] Split into {len(phases)} phases")
        rc = 0
        for i, (ph, name) in enumerate(zip(phases, PHASE_POLICY_NAMES)):
            print(f"--- Phase {i} ({name}) ---")
            rc = max(rc, run_one(ph, name))
        return rc
    else:
        return run_one(qemu_ndjson, "PRIO_ABORT")


if __name__ == "__main__":
    raise SystemExit(main())
EOF
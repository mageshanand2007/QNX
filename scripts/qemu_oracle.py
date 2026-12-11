"""Replay a QNX+QEMU bus capture through the host evidence oracle and verdict.

The QEMU trace is not the canonical refmodel schema, so it is normalised
before ``host.oracle.replay_trace``:

- only DUT events are emitted (``node`` is ``dut``); the scripted background
  station is a peer, not the device under test,
- a ``submit`` opens a submission; after a clean abort the driver re-queues
  the same frame, so the next submit of the same CAN id is folded into the
  same submission (exactly how ``refmodel`` keeps one ``msg_uid`` across a
  re-dispatch) instead of producing a duplicate ``EV_QUEUE_SUBMIT``,
- ``tx_done`` maps to ``EV_TX_ACK``, ``abort_clean_*`` to
  ``EV_ABORT_RESOLVED_CLEAN``, ``abort_late`` to ``EV_ABORT_RESOLVED_LATE``
  and ``arb_lost`` to ``EV_BUS_ARB_LOST``,
- backdated arbitration markers (``arb_start``/``arb_win``) are not emitted:
  the oracle does not need them and their timestamps are intentionally
  reported at SOF time, which would look non-monotonic.

Usage::

    python scripts/qemu_oracle.py
    python scripts/qemu_oracle.py --trace build/qnx/qemu-demo-bus.ndjson --json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from host.oracle import ReplayResult, replay_trace  # noqa: E402
from host.verdict import PolicyVerdict, evaluate_verdict  # noqa: E402
from refmodel.simulator import Policy, TraceEventType, TraceRecord  # noqa: E402

TRACE_PATH = ROOT / "build" / "qnx" / "qemu-demo-bus.ndjson"
EVIDENCE_SOURCE = "QNX_QEMU_CAMPAIGN"

# QEMU trace node names -> canonical node ids (0 is the DUT in host/oracle.py).
NODE_IDS = {"dut": 0, "0": 0}

_ABORT_CLEAN = {"abort_clean", "abort_clean_queued", "abort_clean_arb"}


def load_events(path: Path) -> List[Dict[str, Any]]:
    events = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if isinstance(obj, dict):
            events.append(obj)
    return events


def to_canonical(events: List[Dict[str, Any]]) -> List[TraceRecord]:
    records: List[TraceRecord] = []
    uid_by_key: Dict[tuple, str] = {}
    retry_pending: set = set()
    seq = 0
    counter = 0

    def emit(ts: int, event: TraceEventType, uid: str, nid: int, cid: int) -> None:
        nonlocal seq
        seq += 1
        records.append(TraceRecord(seq=seq, timestamp_ns=int(ts), event=event,
                                   msg_uid=uid, node_id=nid, can_id=int(cid), detail=""))

    for ev in events:
        node = ev.get("node")
        if node not in NODE_IDS:
            continue
        nid = NODE_IDS[node]
        cid = ev.get("id", 0)
        key = (nid, cid)
        name = ev.get("ev", "")
        ts = ev.get("t_ns", 0)

        if name == "submit":
            if key in retry_pending:
                # Re-dispatch of the frame a clean abort withdrew: same
                # submission, so no second EV_QUEUE_SUBMIT.
                retry_pending.discard(key)
            else:
                counter += 1
                uid_by_key[key] = f"qemu-{nid}-{int(cid):03X}-{counter}"
                emit(ts, TraceEventType.EV_QUEUE_SUBMIT, uid_by_key[key], nid, cid)
        elif name == "arb_lost":
            if key in uid_by_key:
                emit(ts, TraceEventType.EV_BUS_ARB_LOST, uid_by_key[key], nid, cid)
                # A frame that lost arbitration is retried: a following submit
                # of the same id belongs to the same submission.
                retry_pending.add(key)
        elif name in _ABORT_CLEAN:
            if key in uid_by_key:
                emit(ts, TraceEventType.EV_ABORT_RESOLVED_CLEAN, uid_by_key[key], nid, cid)
                retry_pending.add(key)
        elif name == "abort_late":
            if key in uid_by_key:
                emit(ts, TraceEventType.EV_ABORT_RESOLVED_LATE, uid_by_key[key], nid, cid)
        elif name == "tx_done":
            if key in uid_by_key:
                emit(ts, TraceEventType.EV_TX_ACK, uid_by_key[key], nid, cid)
                uid_by_key.pop(key, None)
                retry_pending.discard(key)
    return records


def evaluate(trace_path: Path = TRACE_PATH, policy: str = "PRIO_ABORT") -> tuple[ReplayResult, PolicyVerdict]:
    records = to_canonical(load_events(trace_path))
    replay = replay_trace(records)
    verdict = evaluate_verdict(Policy(policy), replay, evidence_source=EVIDENCE_SOURCE)
    return replay, verdict


def main() -> int:
    ap = argparse.ArgumentParser(description="Replay a QNX+QEMU capture through the host oracle and verdict.")
    ap.add_argument("--trace", type=Path, default=TRACE_PATH, help=f"QEMU NDJSON trace (default: {TRACE_PATH})")
    ap.add_argument("--policy", choices=[p.value for p in Policy], default="PRIO_ABORT",
                    help="policy label attached to the verdict (default: PRIO_ABORT)")
    ap.add_argument("--json", action="store_true", help="print the verdict as JSON")
    args = ap.parse_args()

    if not args.trace.exists():
        print(f"[ORACLE] ERROR: trace not found: {args.trace}\n"
              f"         Run scripts/run_qemu_demo.py first.", file=sys.stderr)
        return 2

    replay, verdict = evaluate(args.trace, args.policy)
    if args.json:
        print(json.dumps({"replay": asdict(replay), "verdict": asdict(verdict)},
                         default=str, indent=2))
        return 0

    print(f"[ORACLE] trace      : {args.trace}")
    print(f"[ORACLE] replay     : {'VALID' if replay.valid else 'INVALID'}"
          f" ({len(replay.observations)} DUT submission(s))")
    for err in replay.errors:
        print(f"[ORACLE]   error    : {err}")
    print(f"[ORACLE] DUT max response   : {replay.dut_max_response_ns} ns")
    print(f"[ORACLE] DUT urgent response: "
          f"{replay.dut_urgent_response_ns if replay.dut_urgent_response_ns is not None else 'n/a'} ns")
    print(f"[ORACLE] aborts issued/clean/late: "
          f"{replay.total_aborts_issued}/{replay.total_aborts_clean}/{replay.total_aborts_late}"
          f"  arb losses: {replay.total_arb_losses}")
    print(f"[ORACLE] verdict    : {verdict.status.value} "
          f"(policy {verdict.policy.value}, evidence {verdict.evidence_source})")
    for reason in verdict.reasons:
        print(f"[ORACLE]   reason   : {reason}")
    return 0 if verdict.status.value == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Best-effort converter from a QEMU timed CAN bus NDJSON trace to canonical TraceRecords.

Also provides split_phases() to split a multi-phase trace (FIFO+PRIO+PRIO_ABORT)
into per-phase sub-traces by the largest time gaps between dut submit events.
"""
from __future__ import annotations

import json
from typing import Dict, List


from refmodel.simulator import TraceEventType, TraceRecord


def qemu_trace_to_canonical(qemu_ndjson: str) -> List[TraceRecord]:
    """Best-effort conversion of the QEMU bus NDJSON to canonical TraceRecords.

    Normalisation rules:
    - only DUT events are emitted (the background station is a peer),
    - a ``submit`` opens a submission; after a clean abort or an arbitration
      loss the driver re-dispatches the same frame, so the next submit of the
      same CAN id is folded into the same ``msg_uid`` (refmodel semantics),
    - abort outcomes are attributed to the frame they resolved,
    - backdated arbitration markers (``arb_start``/``arb_win``) are skipped:
      their timestamps are reported at SOF time and would look non-monotonic.
    """
    records: List[TraceRecord] = []
    seq = 0
    uid_by_id: Dict[int, str] = {}
    retry_pending = set()
    submit_counter: Dict[int, int] = {}

    def emit(t_ns: int, event: TraceEventType, uid: str, can_id: int) -> None:
        nonlocal seq
        records.append(TraceRecord(
            seq=seq, timestamp_ns=t_ns, event=event,
            msg_uid=uid, node_id=0, can_id=can_id,
        ))
        seq += 1

    for line in qemu_ndjson.splitlines():
        line = line.strip()
        if not line:
            continue
        raw = json.loads(line)
        ev = raw.get("ev")
        node = raw.get("node", "")
        if node != "dut":
            continue
        can_id = int(raw.get("id", 0))
        t_ns = int(raw.get("t_ns", 0))

        if ev == "submit":
            if can_id in retry_pending:
                retry_pending.discard(can_id)
            else:
                submit_counter[can_id] = submit_counter.get(can_id, 0) + 1
                uid_by_id[can_id] = "dut_0x{:03x}_{}".format(can_id, submit_counter[can_id])
                emit(t_ns, TraceEventType.EV_QUEUE_SUBMIT, uid_by_id[can_id], can_id)

        elif ev == "tx_done":
            if can_id in uid_by_id:
                emit(t_ns, TraceEventType.EV_TX_ACK, uid_by_id.pop(can_id), can_id)

        elif ev in ("abort_clean_queued", "abort_clean_arb"):
            if can_id in uid_by_id:
                emit(t_ns, TraceEventType.EV_ABORT_RESOLVED_CLEAN, uid_by_id[can_id], can_id)
                retry_pending.add(can_id)

        elif ev == "abort_late":
            # Not terminal: the frame still transmits, so the entry stays open
            # for its EV_TX_ACK.
            if can_id in uid_by_id:
                emit(t_ns, TraceEventType.EV_ABORT_RESOLVED_LATE, uid_by_id[can_id], can_id)

        elif ev == "arb_lost":
            if can_id in uid_by_id:
                emit(t_ns, TraceEventType.EV_BUS_ARB_LOST, uid_by_id[can_id], can_id)
                retry_pending.add(can_id)

    return records


def split_phases(qemu_ndjson: str, n_phases: int = 3) -> list:
    lines = qemu_ndjson.splitlines()
    submits = [(i, json.loads(l)) for i, l in enumerate(lines)
               if '"submit"' in l and '"dut"' in l]
    if len(submits) < n_phases:
        return [qemu_ndjson]
    gaps = []
    for k in range(1, len(submits)):
        g = submits[k][1]["t_ns"] - submits[k - 1][1]["t_ns"]
        gaps.append((g, k))
    gaps.sort(reverse=True)
    cut_submit_indices = sorted(k for _, k in gaps[:n_phases - 1])
    cut_lines = sorted(submits[k][0] for k in cut_submit_indices)
    out = []
    prev = 0
    for cl in cut_lines:
        out.append("\n".join(lines[prev:cl]) + "\n")
        prev = cl
    out.append("\n".join(lines[prev:]) + "\n")
    while len(out) < n_phases:
        out.append("")
    return out[:n_phases]

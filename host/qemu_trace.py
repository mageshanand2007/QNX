"""Best-effort converter from a QEMU timed CAN bus NDJSON trace to canonical TraceRecords.

Also provides split_phases() to split a multi-phase trace (FIFO+PRIO+PRIO_ABORT)
into per-phase sub-traces by the largest time gaps between dut submit events.
"""
from __future__ import annotations

import json
from typing import Dict, List


from refmodel.simulator import TraceEventType, TraceRecord


def qemu_trace_to_canonical(qemu_ndjson: str) -> List[TraceRecord]:
    records: List[TraceRecord] = []
    seq = 0
    pending: Dict[int, List[str]] = {}
    submit_counter: Dict[int, int] = {}

    for line in qemu_ndjson.splitlines():
        line = line.strip()
        if not line:
            continue
        raw = json.loads(line)
        ev = raw.get("ev")
        node = raw.get("node", "")
        can_id = int(raw.get("id", 0))
        t_ns = int(raw.get("t_ns", 0))

        if ev == "submit" and node == "dut":
            submit_counter[can_id] = submit_counter.get(can_id, 0) + 1
            uid = "dut_0x{:03x}_{}".format(can_id, submit_counter[can_id])
            records.append(TraceRecord(
                seq=seq, timestamp_ns=t_ns, event=TraceEventType.EV_QUEUE_SUBMIT,
                msg_uid=uid, node_id=0, can_id=can_id,
            ))
            pending.setdefault(can_id, []).append(uid)
            seq += 1

        elif ev == "tx_done" and node == "dut":
            if pending.get(can_id):
                uid = pending[can_id].pop(0)
            else:
                submit_counter[can_id] = submit_counter.get(can_id, 0) + 1
                uid = "dut_0x{:03x}_{}".format(can_id, submit_counter[can_id])
            records.append(TraceRecord(
                seq=seq, timestamp_ns=t_ns, event=TraceEventType.EV_TX_ACK,
                msg_uid=uid, node_id=0, can_id=can_id,
            ))
            seq += 1

        elif ev in ("abort_clean_queued", "abort_clean_arb"):
            uid = "dut_0x{:03x}_abort".format(can_id)
            records.append(TraceRecord(seq=seq, timestamp_ns=t_ns, event=TraceEventType.EV_ABORT_ISSUED,
                                     msg_uid=uid, node_id=0, can_id=can_id))
            seq += 1
            records.append(TraceRecord(seq=seq, timestamp_ns=t_ns, event=TraceEventType.EV_ABORT_RESOLVED_CLEAN,
                                     msg_uid=uid, node_id=0, can_id=can_id))
            seq += 1

        elif ev == "abort_late":
            uid = "dut_0x{:03x}_abort".format(can_id)
            records.append(TraceRecord(seq=seq, timestamp_ns=t_ns, event=TraceEventType.EV_ABORT_ISSUED,
                                     msg_uid=uid, node_id=0, can_id=can_id))
            seq += 1
            records.append(TraceRecord(seq=seq, timestamp_ns=t_ns, event=TraceEventType.EV_ABORT_RESOLVED_LATE,
                                     msg_uid=uid, node_id=0, can_id=can_id))
            seq += 1

        elif ev == "arb_lost" and node == "dut":
            records.append(TraceRecord(seq=seq, timestamp_ns=t_ns, event=TraceEventType.EV_BUS_ARB_LOST,
                                     msg_uid="dut_0x{:03x}".format(can_id), node_id=0, can_id=can_id))
            seq += 1

        elif ev == "arb_win" and node == "dut":
            records.append(TraceRecord(seq=seq, timestamp_ns=t_ns, event=TraceEventType.EV_HW_LOAD,
                                     msg_uid="dut_0x{:03x}".format(can_id), node_id=0, can_id=can_id))
            seq += 1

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

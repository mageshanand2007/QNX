"""Independent trace replay oracle and latency decomposition (E4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from refmodel.simulator import Submission, TraceEventType, TraceRecord


@dataclass(frozen=True)
class FrameObservation:
    msg_uid: str
    node_id: int
    can_id: int
    release_ns: int
    first_hw_load_ns: Optional[int]
    ack_ns: int
    response_ns: int
    deadline_ns: Optional[int]
    deadline_met: Optional[bool]
    aborts_issued: int
    aborts_clean: int
    aborts_late: int
    arb_losses: int


@dataclass(frozen=True)
class ReplayResult:
    valid: bool
    errors: List[str]
    observations: Dict[str, FrameObservation]
    dut_max_response_ns: int
    dut_urgent_response_ns: Optional[int]
    total_aborts_issued: int
    total_aborts_clean: int
    total_aborts_late: int
    total_arb_losses: int


def replay_trace(
    trace: List[TraceRecord],
    submissions: Optional[List[Submission]] = None,
) -> ReplayResult:
    """Validate canonical trace invariants and compute per-message response times."""
    errors: List[str] = []
    sub_map: Dict[str, Submission] = {s.msg_uid: s for s in (submissions or [])}

    prev_ts = -1
    prev_seq = -1

    release_ns: Dict[str, int] = {}
    node_ids: Dict[str, int] = {}
    can_ids: Dict[str, int] = {}
    first_hw_load: Dict[str, int] = {}
    ack_ns: Dict[str, int] = {}
    aborts_issued: Dict[str, int] = {}
    aborts_clean: Dict[str, int] = {}
    aborts_late: Dict[str, int] = {}
    arb_losses: Dict[str, int] = {}

    for rec in trace:
        if rec.seq <= prev_seq:
            errors.append(f"Non-monotonic trace seq {rec.seq} after {prev_seq}")
        prev_seq = rec.seq

        if rec.timestamp_ns < prev_ts:
            errors.append(
                f"Non-monotonic timestamp {rec.timestamp_ns} < {prev_ts} at seq={rec.seq}"
            )
        prev_ts = rec.timestamp_ns

        uid = rec.msg_uid
        node_ids.setdefault(uid, rec.node_id)
        can_ids.setdefault(uid, rec.can_id)

        if rec.event == TraceEventType.EV_QUEUE_SUBMIT:
            if uid in release_ns:
                errors.append(f"Duplicate EV_QUEUE_SUBMIT for {uid}")
            release_ns[uid] = rec.timestamp_ns
        elif rec.event == TraceEventType.EV_HW_LOAD:
            first_hw_load.setdefault(uid, rec.timestamp_ns)
        elif rec.event == TraceEventType.EV_ABORT_ISSUED:
            aborts_issued[uid] = aborts_issued.get(uid, 0) + 1
        elif rec.event == TraceEventType.EV_ABORT_RESOLVED_CLEAN:
            aborts_clean[uid] = aborts_clean.get(uid, 0) + 1
        elif rec.event == TraceEventType.EV_ABORT_RESOLVED_LATE:
            aborts_late[uid] = aborts_late.get(uid, 0) + 1
        elif rec.event == TraceEventType.EV_BUS_ARB_LOST:
            arb_losses[uid] = arb_losses.get(uid, 0) + 1
        elif rec.event == TraceEventType.EV_TX_ACK:
            if uid in ack_ns:
                errors.append(f"Duplicate EV_TX_ACK for {uid}")
            ack_ns[uid] = rec.timestamp_ns

    for uid in release_ns:
        if uid not in ack_ns:
            errors.append(f"Submitted frame {uid} missing EV_TX_ACK (lost frame)")
    for uid in ack_ns:
        if uid not in release_ns:
            errors.append(f"EV_TX_ACK for {uid} without prior EV_QUEUE_SUBMIT")

    observations: Dict[str, FrameObservation] = {}
    dut_max_resp = 0
    dut_urgent_resp: Optional[int] = None
    min_dut_id: Optional[int] = None

    for uid, t_ack in ack_ns.items():
        if uid not in release_ns:
            continue
        t_rel = release_ns[uid]
        resp = t_ack - t_rel
        sub = sub_map.get(uid)
        deadline_ns = sub.deadline_ns if sub is not None else None
        deadline_met = (t_ack <= deadline_ns) if deadline_ns is not None else None
        nid = node_ids[uid]
        cid = can_ids[uid]

        if nid == 0:
            if resp > dut_max_resp:
                dut_max_resp = resp
            if min_dut_id is None or cid < min_dut_id:
                min_dut_id = cid
                dut_urgent_resp = resp

        observations[uid] = FrameObservation(
            msg_uid=uid,
            node_id=nid,
            can_id=cid,
            release_ns=t_rel,
            first_hw_load_ns=first_hw_load.get(uid),
            ack_ns=t_ack,
            response_ns=resp,
            deadline_ns=deadline_ns,
            deadline_met=deadline_met,
            aborts_issued=aborts_issued.get(uid, 0),
            aborts_clean=aborts_clean.get(uid, 0),
            aborts_late=aborts_late.get(uid, 0),
            arb_losses=arb_losses.get(uid, 0),
        )

    return ReplayResult(
        valid=(len(errors) == 0),
        errors=errors,
        observations=observations,
        dut_max_response_ns=dut_max_resp,
        dut_urgent_response_ns=dut_urgent_resp,
        total_aborts_issued=sum(aborts_issued.values()),
        total_aborts_clean=sum(aborts_clean.values()),
        total_aborts_late=sum(aborts_late.values()),
        total_arb_losses=sum(arb_losses.values()),
    )

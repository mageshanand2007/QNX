"""Integer-nanosecond CAN schedulability bound engine (E5 / L0).

Implements:
- T0: Davis, Burns, Bril & Lukkien (2007) exact busy-period response-time analysis
      for ideal priority-ordered CAN queues.
- T1: Unproven heuristic bound (explicitly flagged as non-guarantee).
- T2: Driver-aware extension accounting for single-buffer SJA1000 overhead and
      preemptive abort latency under PRIO_ABORT.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from typing import Dict, List, Optional

from refmodel.simulator import Policy
from refmodel.timing import StuffingMode, frame_duration_ns


class BoundTier(str, Enum):
    T0_DAVIS_2007 = "T0_DAVIS_2007"
    T1_HEURISTIC = "T1_HEURISTIC"
    T2_DRIVER_AWARE = "T2_DRIVER_AWARE"


class BoundPreconditionError(ValueError):
    """Raised or recorded when bound tier preconditions are violated."""


@dataclass(frozen=True)
class MessageStream:
    stream_id: str
    can_id: int
    dlc: int
    period_ns: int
    deadline_ns: int
    jitter_ns: int = 0
    extended: bool = False
    node_id: int = 0


@dataclass(frozen=True)
class BoundResult:
    stream_id: str
    can_id: int
    tier: BoundTier
    applicable: bool
    is_sound_guarantee: bool
    wcrt_ns: Optional[int]
    deadline_ns: int
    schedulable: Optional[bool]
    busy_period_ns: Optional[int]
    instances_checked: int
    tx_time_ns: int
    reason: str = ""


def _ceil_div(num: int, den: int) -> int:
    if den <= 0:
        raise ValueError("Denominator must be positive")
    return (num + den - 1) // den


def _validate_streams(streams: List[MessageStream], bitrate_bps: int, stuffing_mode: StuffingMode) -> Dict[str, int]:
    if not streams:
        raise BoundPreconditionError("Stream set cannot be empty")
    if bitrate_bps <= 0:
        raise BoundPreconditionError(f"bitrate_bps must be positive, got {bitrate_bps}")

    seen_ids = set()
    tx_times: Dict[str, int] = {}
    total_util = Fraction(0, 1)

    for s in streams:
        if s.period_ns <= 0 or s.deadline_ns <= 0:
            raise BoundPreconditionError(f"Stream {s.stream_id} must have positive period and deadline")
        if s.jitter_ns < 0:
            raise BoundPreconditionError(f"Stream {s.stream_id} jitter cannot be negative")
        if s.deadline_ns > s.period_ns:
            raise BoundPreconditionError(
                f"Stream {s.stream_id} has D_m={s.deadline_ns} > T_m={s.period_ns} (exceeds constrained-deadline T0 scope)"
            )
        if s.can_id in seen_ids:
            raise BoundPreconditionError(f"Duplicate CAN ID {s.can_id:#x} violates strict priority ordering")
        seen_ids.add(s.can_id)

        c_ns = frame_duration_ns(s.dlc, bitrate_bps, extended=s.extended, stuffing_mode=stuffing_mode)
        tx_times[s.stream_id] = c_ns
        total_util += Fraction(c_ns, s.period_ns)

    if total_util > 1:
        raise BoundPreconditionError(f"Bus utilization {float(total_util):.4f} exceeds 1.0")

    return tx_times


def _compute_davis_t0_stream(
    target: MessageStream,
    ordered: List[MessageStream],
    tx_times: Dict[str, int],
    bit_time_ns: int,
    extra_blocking_ns: int = 0,
    extra_jitter_ns: int = 0,
) -> BoundResult:
    c_m = tx_times[target.stream_id]
    hp_streams = [s for s in ordered if s.can_id < target.can_id]
    lp_streams = [s for s in ordered if s.can_id > target.can_id]

    b_m = max((tx_times[s.stream_id] for s in lp_streams), default=0) + extra_blocking_ns
    j_m = target.jitter_ns + extra_jitter_ns
    hep_streams = hp_streams + [target]

    # 1. Busy-period fixed point (Davis et al. 2007, eq. 10)
    t = c_m
    max_t_cap = max(s.period_ns for s in ordered) * 1000
    for _ in range(100_000):
        next_t = b_m + sum(
            _ceil_div(t + s.jitter_ns + (extra_jitter_ns if s is target else 0), s.period_ns)
            * tx_times[s.stream_id]
            for s in hep_streams
        )
        if next_t == t:
            break
        if next_t > max_t_cap:
            return BoundResult(
                stream_id=target.stream_id,
                can_id=target.can_id,
                tier=BoundTier.T0_DAVIS_2007,
                applicable=True,
                is_sound_guarantee=True,
                wcrt_ns=None,
                deadline_ns=target.deadline_ns,
                schedulable=False,
                busy_period_ns=None,
                instances_checked=0,
                tx_time_ns=c_m,
                reason="Busy-period fixed point did not converge within safety cap",
            )
        t = next_t

    q_count = _ceil_div(t + j_m, target.period_ns)
    max_r = 0
    for q in range(q_count):
        w = b_m + (q * c_m)
        while True:
            next_w = (
                b_m
                + (q * c_m)
                + sum(
                    _ceil_div(w + s.jitter_ns + bit_time_ns, s.period_ns) * tx_times[s.stream_id]
                    for s in hp_streams
                )
            )
            if next_w == w:
                break
            if next_w > max_t_cap:
                return BoundResult(
                    stream_id=target.stream_id,
                    can_id=target.can_id,
                    tier=BoundTier.T0_DAVIS_2007,
                    applicable=True,
                    is_sound_guarantee=True,
                    wcrt_ns=None,
                    deadline_ns=target.deadline_ns,
                    schedulable=False,
                    busy_period_ns=t,
                    instances_checked=q + 1,
                    tx_time_ns=c_m,
                    reason="Instance queueing recurrence did not converge",
                )
            w = next_w

        r_q = j_m + w - (q * target.period_ns) + c_m
        if r_q > max_r:
            max_r = r_q

    return BoundResult(
        stream_id=target.stream_id,
        can_id=target.can_id,
        tier=BoundTier.T0_DAVIS_2007,
        applicable=True,
        is_sound_guarantee=True,
        wcrt_ns=max_r,
        deadline_ns=target.deadline_ns,
        schedulable=(max_r <= target.deadline_ns),
        busy_period_ns=t,
        instances_checked=q_count,
        tx_time_ns=c_m,
    )


def compute_bounds(
    streams: List[MessageStream],
    bitrate_bps: int,
    tier: BoundTier,
    policy: Policy = Policy.PRIO_ABORT,
    stuffing_mode: StuffingMode = StuffingMode.WORST_CASE_DAVIS_2007,
    driver_overhead_ns: int = 0,
    abort_issue_delay_ns: int = 0,
) -> List[BoundResult]:
    """Compute response-time bounds under the requested tier and driver policy."""
    ordered = sorted(streams, key=lambda s: s.can_id)
    tx_times = _validate_streams(ordered, bitrate_bps, stuffing_mode)
    bit_time_ns = _ceil_div(1_000_000_000, bitrate_bps)

    results: List[BoundResult] = []
    for target in ordered:
        if tier == BoundTier.T0_DAVIS_2007:
            if policy != Policy.PRIO_ABORT and target.node_id == 0:
                results.append(
                    BoundResult(
                        stream_id=target.stream_id,
                        can_id=target.can_id,
                        tier=tier,
                        applicable=False,
                        is_sound_guarantee=False,
                        wcrt_ns=None,
                        deadline_ns=target.deadline_ns,
                        schedulable=None,
                        busy_period_ns=None,
                        instances_checked=0,
                        tx_time_ns=tx_times[target.stream_id],
                        reason=f"T0 ideal-driver assumption does not hold for DUT policy {policy.value}",
                    )
                )
                continue
            results.append(_compute_davis_t0_stream(target, ordered, tx_times, bit_time_ns))

        elif tier == BoundTier.T1_HEURISTIC:
            base = _compute_davis_t0_stream(target, ordered, tx_times, bit_time_ns)
            max_c = max(tx_times.values())
            heur_wcrt = (base.wcrt_ns + max_c) if base.wcrt_ns is not None else None
            results.append(
                BoundResult(
                    stream_id=target.stream_id,
                    can_id=target.can_id,
                    tier=BoundTier.T1_HEURISTIC,
                    applicable=True,
                    is_sound_guarantee=False,
                    wcrt_ns=heur_wcrt,
                    deadline_ns=target.deadline_ns,
                    schedulable=(heur_wcrt <= target.deadline_ns) if heur_wcrt is not None else False,
                    busy_period_ns=base.busy_period_ns,
                    instances_checked=base.instances_checked,
                    tx_time_ns=base.tx_time_ns,
                    reason="T1 unproven heuristic (base T0 + single-frame margin; not a formal guarantee)",
                )
            )

        elif tier == BoundTier.T2_DRIVER_AWARE:
            if policy == Policy.FIFO and target.node_id == 0:
                results.append(
                    BoundResult(
                        stream_id=target.stream_id,
                        can_id=target.can_id,
                        tier=BoundTier.T2_DRIVER_AWARE,
                        applicable=False,
                        is_sound_guarantee=False,
                        wcrt_ns=None,
                        deadline_ns=target.deadline_ns,
                        schedulable=None,
                        busy_period_ns=None,
                        instances_checked=0,
                        tx_time_ns=tx_times[target.stream_id],
                        reason="Priority-based T2 bound is inapplicable to FIFO DUT policy",
                    )
                )
                continue

            # For PRIO (no abort), a single lower-priority DUT frame in TXB can cause HoL blocking
            # beyond standard T0 if background HP frames keep preempting it; flag T2 as incomplete for PRIO.
            if policy == Policy.PRIO and target.node_id == 0:
                results.append(
                    BoundResult(
                        stream_id=target.stream_id,
                        can_id=target.can_id,
                        tier=BoundTier.T2_DRIVER_AWARE,
                        applicable=False,
                        is_sound_guarantee=False,
                        wcrt_ns=None,
                        deadline_ns=target.deadline_ns,
                        schedulable=None,
                        busy_period_ns=None,
                        instances_checked=0,
                        tx_time_ns=tx_times[target.stream_id],
                        reason="PRIO without abort suffers unbounded HoL inversion under saturated HP bus traffic",
                    )
                )
                continue

            # PRIO_ABORT: driver dispatch overhead + abort trigger window (if preempting active frame)
            delta_driver = driver_overhead_ns + abort_issue_delay_ns
            base = _compute_davis_t0_stream(
                target,
                ordered,
                tx_times,
                bit_time_ns,
                extra_blocking_ns=0,
                extra_jitter_ns=delta_driver,
            )
            results.append(
                BoundResult(
                    stream_id=target.stream_id,
                    can_id=target.can_id,
                    tier=BoundTier.T2_DRIVER_AWARE,
                    applicable=base.applicable,
                    is_sound_guarantee=False,  # Pending external peer proof per TOOLS_AND_TECHNOLOGIES.md §6.2
                    wcrt_ns=base.wcrt_ns,
                    deadline_ns=base.deadline_ns,
                    schedulable=base.schedulable,
                    busy_period_ns=base.busy_period_ns,
                    instances_checked=base.instances_checked,
                    tx_time_ns=base.tx_time_ns,
                    reason="T2 proposed driver-aware bound (PRIO_ABORT with driver/abort overhead; draft pending review)",
                )
            )
    return results

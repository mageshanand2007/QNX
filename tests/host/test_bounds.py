"""L0 verification tests for the integer-nanosecond CAN bound engine."""

import pytest

from host.bounds import (
    BoundPreconditionError,
    BoundTier,
    MessageStream,
    compute_bounds,
)
from refmodel.simulator import Policy
from refmodel.timing import StuffingMode, frame_duration_ns, worst_case_frame_bits


def test_davis_2007_worst_case_bit_lengths() -> None:
    # Standard 11-bit DLC=8: 47 + 64 + floor((34 + 64 - 1)/4) = 111 + 24 = 135 bits
    assert worst_case_frame_bits(8, extended=False) == 135
    # Standard 11-bit DLC=0: 47 + 0 + floor(33/4) = 47 + 8 = 55 bits
    assert worst_case_frame_bits(0, extended=False) == 55
    # Extended 29-bit DLC=8: 67 + 64 + floor((54 + 64 - 1)/4) = 131 + 29 = 160 bits
    assert worst_case_frame_bits(8, extended=True) == 160
    # At 500 kbps, 1 bit = 2000 ns -> 135 bits = 270,000 ns exact integer
    assert frame_duration_ns(8, 500_000, extended=False) == 270_000
    assert (
        frame_duration_ns(8, 500_000, extended=False, stuffing_mode=StuffingMode.UNSTUFFED_NOMINAL)
        == 222_000
    )


def test_t0_multi_instance_busy_period_hand_checked() -> None:
    # Two streams at 500 kbps:
    # m1: id=0x100, dlc=8 -> C1 = 270_000 ns, T1 = 400_000 ns, D1 = 400_000 ns
    # m2: id=0x200, dlc=8 -> C2 = 270_000 ns, T2 = 1_200_000 ns, D2 = 1_200_000 ns
    # For m2: B2 = 0, t starts at 270_000 ->
    #   t=270_000 -> ceil(270/400)*270 + 270 = 540_000
    #   t=540_000 -> ceil(540/400)*270 + 270 = 810_000
    #   t=810_000 -> ceil(810/400)*270 + 270 = 1_080_000
    #   t=1_080_000 -> ceil(1080/400)*270 + 270 = 1_080_000 (converged, Q=1)
    #   w(0): starts 0 -> bit_ns=2000 -> ceil(2000/400000)*270k = 270_000
    #   w=270_000 -> ceil(272000/400000)*270k = 270_000 -> R2 = 270_000 + 270_000 = 540_000 ns.
    streams = [
        MessageStream("m1", can_id=0x100, dlc=8, period_ns=400_000, deadline_ns=400_000),
        MessageStream("m2", can_id=0x200, dlc=8, period_ns=1_200_000, deadline_ns=1_200_000),
    ]
    res = compute_bounds(streams, bitrate_bps=500_000, tier=BoundTier.T0_DAVIS_2007)
    by_id = {r.stream_id: r for r in res}

    assert by_id["m1"].applicable is True
    assert by_id["m1"].is_sound_guarantee is True
    assert by_id["m1"].wcrt_ns == 540_000  # C1 + B1 (270k + 270k)
    assert by_id["m1"].schedulable is False  # 540k > D1 (400k)

    assert by_id["m2"].wcrt_ns == 540_000
    assert by_id["m2"].busy_period_ns == 1_080_000
    assert by_id["m2"].instances_checked == 1
    assert by_id["m2"].schedulable is True


def test_t0_checks_multiple_instances_in_busy_period() -> None:
    # m1 jitter forces Q_m1 > 1 when busy period exceeds T1
    streams = [
        MessageStream("m1", can_id=0x100, dlc=8, period_ns=500_000, deadline_ns=500_000, jitter_ns=300_000),
        MessageStream("m2", can_id=0x200, dlc=8, period_ns=2_000_000, deadline_ns=2_000_000),
    ]
    res = compute_bounds(streams, bitrate_bps=500_000, tier=BoundTier.T0_DAVIS_2007)
    m1 = next(r for r in res if r.stream_id == "m1")
    assert m1.instances_checked >= 2
    assert m1.wcrt_ns is not None and m1.wcrt_ns >= m1.tx_time_ns


def test_precondition_rejections() -> None:
    # Utilization > 100%
    overloaded = [
        MessageStream("a", can_id=0x100, dlc=8, period_ns=300_000, deadline_ns=300_000),
        MessageStream("b", can_id=0x200, dlc=8, period_ns=300_000, deadline_ns=300_000),
    ]
    with pytest.raises(BoundPreconditionError, match="utilization"):
        compute_bounds(overloaded, bitrate_bps=500_000, tier=BoundTier.T0_DAVIS_2007)

    # Duplicate CAN IDs
    dup = [
        MessageStream("a", can_id=0x100, dlc=2, period_ns=1_000_000, deadline_ns=1_000_000),
        MessageStream("b", can_id=0x100, dlc=2, period_ns=1_000_000, deadline_ns=1_000_000),
    ]
    with pytest.raises(BoundPreconditionError, match="Duplicate CAN ID"):
        compute_bounds(dup, bitrate_bps=500_000, tier=BoundTier.T0_DAVIS_2007)

    # D_m > T_m
    unconstrained = [
        MessageStream("a", can_id=0x100, dlc=2, period_ns=500_000, deadline_ns=600_000),
    ]
    with pytest.raises(BoundPreconditionError, match="exceeds constrained-deadline"):
        compute_bounds(unconstrained, bitrate_bps=500_000, tier=BoundTier.T0_DAVIS_2007)


def test_tier_and_policy_distinctions() -> None:
    streams = [
        MessageStream("dut_hi", can_id=0x050, dlc=4, period_ns=1_000_000, deadline_ns=1_000_000, node_id=0),
        MessageStream("bg_mid", can_id=0x100, dlc=8, period_ns=1_000_000, deadline_ns=1_000_000, node_id=1),
        MessageStream("dut_lo", can_id=0x400, dlc=8, period_ns=2_000_000, deadline_ns=2_000_000, node_id=0),
    ]

    # T0 is inapplicable to DUT streams under FIFO or non-aborting PRIO
    t0_fifo = compute_bounds(streams, 500_000, BoundTier.T0_DAVIS_2007, policy=Policy.FIFO)
    assert all(not r.applicable for r in t0_fifo if r.stream_id.startswith("dut"))

    # T1 is never marked as a sound guarantee
    t1 = compute_bounds(streams, 500_000, BoundTier.T1_HEURISTIC, policy=Policy.PRIO_ABORT)
    assert all(not r.is_sound_guarantee for r in t1)

    # T2 accounts for driver_overhead_ns + abort_issue_delay_ns on PRIO_ABORT
    t2_zero = compute_bounds(streams, 500_000, BoundTier.T2_DRIVER_AWARE, policy=Policy.PRIO_ABORT)
    t2_ovh = compute_bounds(
        streams,
        500_000,
        BoundTier.T2_DRIVER_AWARE,
        policy=Policy.PRIO_ABORT,
        driver_overhead_ns=10_000,
        abort_issue_delay_ns=5_000,
    )
    assert t2_ovh[0].wcrt_ns is not None and t2_zero[0].wcrt_ns is not None
    assert t2_ovh[0].wcrt_ns > t2_zero[0].wcrt_ns

    # T2 marks FIFO and PRIO (no abort) DUT streams inapplicable
    t2_prio = compute_bounds(streams, 500_000, BoundTier.T2_DRIVER_AWARE, policy=Policy.PRIO)
    assert t2_prio[0].applicable is False

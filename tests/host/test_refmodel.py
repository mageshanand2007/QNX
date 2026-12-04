"""L1 verification tests for the independent Python discrete-event reference model."""

from host.oracle import replay_trace
from host.schema import sha256_bytes, trace_to_ndjson
from refmodel.simulator import (
    BusConfig,
    CanFrame,
    Policy,
    RefModelSimulator,
    Submission,
    TraceEventType,
)


def test_refmodel_abort_case_a_clean_while_bus_busy() -> None:
    # Background node 1 grabs the bus at t=0; DUT loads low-prio 0x400 at t=1_000 (PENDING),
    # then urgent 0x020 arrives at t=10_000 while 0x400 is still PENDING -> clean abort!
    subs = [
        Submission("bg_0", node_id=1, release_ns=0, frame=CanFrame(0x100, 8)),
        Submission("dut_low", node_id=0, release_ns=1_000, frame=CanFrame(0x400, 8)),
        Submission("dut_hi", node_id=0, release_ns=10_000, frame=CanFrame(0x020, 4)),
    ]
    sim = RefModelSimulator(Policy.PRIO_ABORT, BusConfig(bitrate_bps=500_000))
    trace = sim.run(subs)
    replay = replay_trace(trace, subs)

    assert replay.valid is True
    assert sim.aborts_issued == 1
    assert sim.aborts_clean == 1
    assert sim.aborts_late == 0
    assert replay.observations["dut_hi"].ack_ns < replay.observations["dut_low"].ack_ns


def test_refmodel_abort_case_b_late_abort_after_winning_arbitration() -> None:
    # DUT loads 0x400 at t=0 and immediately wins arbitration (arb ends at 13*2000=26_000 ns).
    # Urgent 0x020 arrives at t=40_000 (already ON_BUS) -> CMR.AT resolves LATE at TX_ACK.
    subs = [
        Submission("dut_low", node_id=0, release_ns=0, frame=CanFrame(0x400, 8)),
        Submission("dut_hi", node_id=0, release_ns=40_000, frame=CanFrame(0x020, 4)),
    ]
    sim = RefModelSimulator(Policy.PRIO_ABORT, BusConfig(bitrate_bps=500_000))
    trace = sim.run(subs)
    replay = replay_trace(trace, subs)

    assert replay.valid is True
    assert sim.aborts_issued == 1
    assert sim.aborts_clean == 0
    assert sim.aborts_late == 1
    assert replay.observations["dut_low"].ack_ns < replay.observations["dut_hi"].ack_ns
    assert any(r.event == TraceEventType.EV_ABORT_RESOLVED_LATE for r in trace)


def test_refmodel_abort_case_c_arb_loss_triggers_clean_abort() -> None:
    # Both bg_0 (0x050) and dut_low (0x400) contend at t=0.
    # Arbitration takes 13*2000 = 26_000 ns; urgent dut_hi (0x020) arrives at t=10_000
    # mid-arbitration. At t=26_000 dut_low loses arbitration -> clean abort suppresses retry!
    subs = [
        Submission("bg_0", node_id=1, release_ns=0, frame=CanFrame(0x050, 8)),
        Submission("dut_low", node_id=0, release_ns=0, frame=CanFrame(0x400, 8)),
        Submission("dut_hi", node_id=0, release_ns=10_000, frame=CanFrame(0x020, 4)),
    ]
    sim = RefModelSimulator(Policy.PRIO_ABORT, BusConfig(bitrate_bps=500_000))
    trace = sim.run(subs)
    replay = replay_trace(trace, subs)

    assert replay.valid is True
    assert sim.arb_losses == 1
    assert sim.aborts_issued == 1
    assert sim.aborts_clean == 1
    assert sim.aborts_late == 0
    assert replay.observations["dut_hi"].ack_ns < replay.observations["dut_low"].ack_ns
    assert any(
        r.event == TraceEventType.EV_ABORT_RESOLVED_CLEAN and r.detail == "arb_lost_suppressed"
        for r in trace
    )


def test_refmodel_same_id_order_preserved_across_abort() -> None:
    subs = [
        Submission("bg_0", node_id=1, release_ns=0, frame=CanFrame(0x100, 8)),
        Submission("dut_same_1", node_id=0, release_ns=1_000, frame=CanFrame(0x200, 4)),
        Submission("dut_same_2", node_id=0, release_ns=5_000, frame=CanFrame(0x200, 4)),
        Submission("dut_urgent", node_id=0, release_ns=10_000, frame=CanFrame(0x050, 4)),
    ]
    sim = RefModelSimulator(Policy.PRIO_ABORT, BusConfig(bitrate_bps=500_000))
    trace = sim.run(subs)
    replay = replay_trace(trace, subs)

    assert replay.valid is True
    assert replay.observations["dut_urgent"].ack_ns < replay.observations["dut_same_1"].ack_ns
    assert replay.observations["dut_same_1"].ack_ns < replay.observations["dut_same_2"].ack_ns


def test_refmodel_independent_run_determinism_sha256() -> None:
    subs = [
        Submission("bg_0", node_id=1, release_ns=0, frame=CanFrame(0x060, 8)),
        Submission("dut_0", node_id=0, release_ns=0, frame=CanFrame(0x500, 8)),
        Submission("dut_1", node_id=0, release_ns=10_000, frame=CanFrame(0x020, 4)),
    ]
    hashes = []
    for _ in range(3):
        sim = RefModelSimulator(Policy.PRIO_ABORT, BusConfig(bitrate_bps=500_000))
        ndjson = trace_to_ndjson(sim.run(subs))
        hashes.append(sha256_bytes(ndjson.encode("utf-8")))

    assert hashes[0] == hashes[1] == hashes[2]

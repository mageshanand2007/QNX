"""End-to-end host evidence pipeline tests (E2 -> RefModel -> E3 -> E4 -> E6 -> E7)."""

from pathlib import Path

from host.oracle import replay_trace
from host.reporter import write_csv_summary, write_html_report
from host.schema import RunManifest, parse_ndjson_trace, sha256_bytes, trace_to_ndjson
from host.verdict import VerdictStatus, evaluate_verdict
from host.workload import WorkloadSpec, generate_workload, load_workload, save_workload
from refmodel.simulator import BusConfig, Policy, RefModelSimulator, TraceEventType, TraceRecord
from refmodel.timing import StuffingMode


def test_paired_policies_distinguish_priority_inversion(tmp_path: Path) -> None:
    # Background bg_0 starts at t=0 (0..270 us); dut_low_0 loads at t=5 us;
    # urgent dut_urgent_0 arrives at t=50 us with a 500 us deadline (t=550 us).
    # FIFO and non-aborting PRIO both miss the urgent deadline due to HoL blocking,
    # whereas PRIO_ABORT aborts dut_low_0 and transmits dut_urgent_0 at 270..460 us.
    spec = WorkloadSpec(
        seed=42,
        horizon_ns=10_000_000,
        low_prio_burst_count=6,
        urgent_can_id=0x020,
        urgent_release_ns=50_000,
        urgent_deadline_ns=500_000,
        background_period_ns=800_000,
    )
    subs = generate_workload(spec)
    workload_path = tmp_path / "workload.json"
    save_workload(workload_path, spec, subs)
    assert load_workload(workload_path) == subs

    replays = {}
    verdicts = {}
    for policy in (Policy.FIFO, Policy.PRIO, Policy.PRIO_ABORT):
        sim = RefModelSimulator(policy, BusConfig(bitrate_bps=spec.bitrate_bps))
        trace = sim.run(subs)
        ndjson = trace_to_ndjson(trace)
        digest = sha256_bytes(ndjson.encode("utf-8"))

        # Round-trip NDJSON serialization
        parsed = parse_ndjson_trace(ndjson)
        assert parsed == trace

        manifest = RunManifest(
            schema_version="1.0.0",
            run_id=f"test_{policy.value}",
            evidence_source="MODEL_ONLY_REFMODEL",
            policy=policy,
            seed=spec.seed,
            bitrate_bps=spec.bitrate_bps,
            stuffing_mode=StuffingMode.WORST_CASE_DAVIS_2007,
            trace_sha256=digest,
            event_count=len(parsed),
        )
        assert manifest.to_dict()["policy"] == policy.value

        replay = replay_trace(parsed, subs)
        verdict = evaluate_verdict(policy, replay, evidence_source="MODEL_ONLY_REFMODEL")
        replays[policy] = replay
        verdicts[policy] = verdict

    assert verdicts[Policy.PRIO_ABORT].status == VerdictStatus.PASS
    assert verdicts[Policy.PRIO].status == VerdictStatus.VIOLATION
    assert verdicts[Policy.FIFO].status == VerdictStatus.VIOLATION
    assert "dut_urgent_0" in verdicts[Policy.PRIO].deadline_misses
    assert "dut_urgent_0" in verdicts[Policy.FIFO].deadline_misses

    urgent_pa = replays[Policy.PRIO_ABORT].dut_urgent_response_ns
    urgent_fifo = replays[Policy.FIFO].dut_urgent_response_ns
    urgent_prio = replays[Policy.PRIO].dut_urgent_response_ns
    assert urgent_pa is not None and urgent_fifo is not None and urgent_prio is not None
    assert urgent_pa < urgent_prio < urgent_fifo

    csv_path = tmp_path / "summary.csv"
    html_path = tmp_path / "report.html"
    write_csv_summary(csv_path, replays, verdicts)
    write_html_report(html_path, replays, verdicts)

    assert "PRIO_ABORT,MODEL_ONLY_REFMODEL,PASS" in csv_path.read_text(encoding="utf-8")
    html_text = html_path.read_text(encoding="utf-8")
    assert "MODEL-ONLY REFERENCE SIMULATION" in html_text
    assert "PRIO_ABORT" in html_text


def test_oracle_flags_corrupted_trace_as_invalid() -> None:
    bad_trace = [
        TraceRecord(
            seq=0,
            timestamp_ns=1000,
            event=TraceEventType.EV_QUEUE_SUBMIT,
            msg_uid="m1",
            node_id=0,
            can_id=0x100,
        ),
        # Missing EV_TX_ACK for m1 -> lost frame
    ]
    replay = replay_trace(bad_trace)
    verdict = evaluate_verdict(Policy.PRIO_ABORT, replay)
    assert replay.valid is False
    assert verdict.status == VerdictStatus.INVALID
    assert any("missing EV_TX_ACK" in r for r in verdict.reasons)

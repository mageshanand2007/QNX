"""Tests for the QNX+QEMU -> host-oracle adapter.

The adapter (`host/qemu_trace.py`) is what lets a real QEMU capture produce a
formal PASS/VIOLATION verdict. These tests use small synthetic QEMU traces so
the mapping rules are checked without booting QEMU:

- a clean abort followed by a re-dispatch is one submission, not two,
- a late abort keeps the frame's single completion,
- the oracle validates the resulting canonical trace and the verdict reflects it,
- background-station traffic is not attributed to the DUT.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from host.oracle import ReplayResult, replay_trace  # noqa: E402
from host.qemu_trace import qemu_trace_to_canonical  # noqa: E402
from host.verdict import PolicyVerdict, evaluate_verdict  # noqa: E402
from refmodel.simulator import Policy  # noqa: E402


def frame(ev: str, t: int, cid: int, node: str = "dut") -> dict:
    return {"t_ns": t, "ev": ev, "node": node, "id": cid, "dlc": 8,
            "eff": 0, "rtr": 0, "data": [0, 1, 2, 3, 4, 5, 6, 7]}


def write_trace(tmp_path: Path, events: list[dict]) -> Path:
    path = tmp_path / "trace.ndjson"
    lines = [json.dumps({"ev": "meta", "bitrate_bps": 20000, "bit_time_ns": 50000})]
    lines += [json.dumps(e) for e in events]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def evaluate(path: Path) -> tuple[ReplayResult, PolicyVerdict]:
    records = qemu_trace_to_canonical(path.read_text(encoding="utf-8"))
    replay = replay_trace(records)
    verdict = evaluate_verdict(Policy.PRIO_ABORT, replay, evidence_source="QNX_QEMU_CAMPAIGN")
    return replay, verdict


def test_clean_abort_retry_is_one_submission(tmp_path: Path) -> None:
    path = write_trace(tmp_path, [
        frame("submit", 1_000_000, 0x400),
        frame("abort_clean_queued", 1_100_000, 0x400),
        frame("submit", 1_200_000, 0x400),   # re-dispatch of the same frame
        frame("tx_done", 7_500_000, 0x400),
        frame("submit", 7_600_000, 0x050),
        frame("tx_done", 13_200_000, 0x050),
    ])
    records = qemu_trace_to_canonical(path.read_text(encoding="utf-8"))
    submits = [r for r in records if r.event.value == "EV_QUEUE_SUBMIT"]
    assert len(submits) == 2, "the re-dispatch must not be a second submission"

    replay, verdict = evaluate(path)
    assert replay.valid, replay.errors
    assert len(replay.observations) == 2
    assert replay.total_aborts_clean == 1
    obs = replay.observations[submits[0].msg_uid]
    assert obs.release_ns == 1_000_000
    assert obs.ack_ns == 7_500_000
    assert obs.response_ns == 6_500_000
    assert obs.aborts_clean == 1
    assert verdict.status.value == "PASS"


def test_late_abort_keeps_single_completion(tmp_path: Path) -> None:
    path = write_trace(tmp_path, [
        frame("submit", 2_000_000, 0x401),
        frame("abort_late", 2_300_000, 0x401),
        frame("tx_done", 8_000_000, 0x401),
    ])
    replay, verdict = evaluate(path)
    assert replay.valid, replay.errors
    obs = next(iter(replay.observations.values()))
    assert obs.aborts_late == 1
    assert obs.response_ns == 6_000_000
    assert verdict.status.value == "PASS"


def test_background_traffic_is_not_attributed_to_dut(tmp_path: Path) -> None:
    path = write_trace(tmp_path, [
        frame("bg_inject", 0, 0x300, node="bg"),
        frame("arb_start", 0, 0x300, node="bg"),
        frame("tx_done", 6_150_000, 0x300, node="bg"),
        frame("submit", 6_200_000, 0x400),
        frame("tx_done", 12_400_000, 0x400),
    ])
    records = qemu_trace_to_canonical(path.read_text(encoding="utf-8"))
    assert all(r.node_id == 0 for r in records)
    assert len([r for r in records if r.event.value == "EV_TX_ACK"]) == 1
    replay, verdict = evaluate(path)
    assert replay.valid, replay.errors
    assert len(replay.observations) == 1
    assert verdict.status.value == "PASS"


def test_arbitration_loss_is_counted(tmp_path: Path) -> None:
    path = write_trace(tmp_path, [
        frame("submit", 3_000_000, 0x400),
        frame("arb_lost", 3_500_000, 0x400),
        frame("submit", 9_000_000, 0x400),
        frame("tx_done", 15_200_000, 0x400),
    ])
    replay, verdict = evaluate(path)
    assert replay.valid, replay.errors
    assert replay.total_arb_losses == 1
    obs = next(iter(replay.observations.values()))
    assert obs.arb_losses == 1
    assert obs.response_ns == 12_200_000

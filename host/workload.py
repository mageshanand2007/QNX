"""Seeded synthetic CAN workload generator and JSON serializer (E2)."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import random
from typing import Any, Dict, List

from refmodel.simulator import CanFrame, Submission


@dataclass(frozen=True)
class WorkloadSpec:
    seed: int
    horizon_ns: int = 20_000_000  # 20 ms default window
    bitrate_bps: int = 500_000
    low_prio_burst_count: int = 6
    urgent_can_id: int = 0x020
    urgent_release_ns: int = 150_000
    urgent_deadline_ns: int = 1_500_000
    background_period_ns: int = 600_000


def generate_workload(spec: WorkloadSpec) -> List[Submission]:
    """Generate a reproducible priority-inversion stress workload.

    Node 0 (DUT) submits a burst of low-priority frames first, followed by an
    urgent high-priority frame while competing background traffic contends on
    the bus (node 1 and node 2).
    """
    rng = random.Random(spec.seed)
    subs: List[Submission] = []

    # Low-priority burst queued at DUT (node 0) starting shortly after initial bus traffic
    for i in range(spec.low_prio_burst_count):
        can_id = 0x400 + (i * 0x10)
        dlc = 8
        payload = bytes((rng.randint(0, 255) for _ in range(dlc)))
        release_ns = 5_000 + (i * 5_000)
        subs.append(
            Submission(
                msg_uid=f"dut_low_{i}",
                node_id=0,
                release_ns=release_ns,
                frame=CanFrame(can_id=can_id, dlc=dlc, payload=payload),
                deadline_ns=release_ns + spec.horizon_ns,
            )
        )

    # Background high-priority bus saturation from node 1 & node 2
    t = 0
    bg_idx = 0
    while t < spec.horizon_ns:
        bg_id = 0x060 if (bg_idx % 2 == 0) else 0x120
        node_id = 1 if (bg_idx % 2 == 0) else 2
        dlc = 8
        payload = bytes((rng.randint(0, 255) for _ in range(dlc)))
        subs.append(
            Submission(
                msg_uid=f"bg_{bg_idx}",
                node_id=node_id,
                release_ns=t,
                frame=CanFrame(can_id=bg_id, dlc=dlc, payload=payload),
                deadline_ns=t + spec.background_period_ns,
            )
        )
        t += spec.background_period_ns + rng.randint(0, 50_000)
        bg_idx += 1

    # Urgent DUT frame arriving while low-priority frames are queued/contending
    urgent_payload = bytes((rng.randint(0, 255) for _ in range(4)))
    subs.append(
        Submission(
            msg_uid="dut_urgent_0",
            node_id=0,
            release_ns=spec.urgent_release_ns,
            frame=CanFrame(can_id=spec.urgent_can_id, dlc=4, payload=urgent_payload),
            deadline_ns=spec.urgent_release_ns + spec.urgent_deadline_ns,
        )
    )

    subs.sort(key=lambda s: (s.release_ns, s.node_id, s.frame.can_id, s.msg_uid))
    return subs


def save_workload(path: Path, spec: WorkloadSpec, submissions: List[Submission]) -> None:
    payload: Dict[str, Any] = {
        "schema_version": "1.0.0",
        "spec": {
            "seed": spec.seed,
            "horizon_ns": spec.horizon_ns,
            "bitrate_bps": spec.bitrate_bps,
            "low_prio_burst_count": spec.low_prio_burst_count,
            "urgent_can_id": spec.urgent_can_id,
            "urgent_release_ns": spec.urgent_release_ns,
            "urgent_deadline_ns": spec.urgent_deadline_ns,
            "background_period_ns": spec.background_period_ns,
        },
        "submissions": [
            {
                "msg_uid": s.msg_uid,
                "node_id": s.node_id,
                "release_ns": s.release_ns,
                "can_id": s.frame.can_id,
                "dlc": s.frame.dlc,
                "extended": s.frame.extended,
                "rtr": s.frame.rtr,
                "payload_hex": s.frame.payload.hex(),
                "deadline_ns": s.deadline_ns,
            }
            for s in submissions
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_workload(path: Path) -> List[Submission]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    out: List[Submission] = []
    for item in raw["submissions"]:
        out.append(
            Submission(
                msg_uid=str(item["msg_uid"]),
                node_id=int(item["node_id"]),
                release_ns=int(item["release_ns"]),
                frame=CanFrame(
                    can_id=int(item["can_id"]),
                    dlc=int(item["dlc"]),
                    payload=bytes.fromhex(item.get("payload_hex", "")),
                    extended=bool(item.get("extended", False)),
                    rtr=bool(item.get("rtr", False)),
                ),
                deadline_ns=int(item["deadline_ns"]) if item.get("deadline_ns") is not None else None,
            )
        )
    return out

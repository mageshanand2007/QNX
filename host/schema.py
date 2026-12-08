"""Canonical schemas, NDJSON trace serialization, and SHA-256 helpers."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List

from refmodel.simulator import Policy, TraceEventType, TraceRecord
from refmodel.timing import StuffingMode

SCHEMA_VERSION = "1.0.0"


@dataclass(frozen=True)
class RunManifest:
    schema_version: str
    run_id: str
    evidence_source: str  # "MODEL_ONLY_REFMODEL" or "QNX_QEMU_CAMPAIGN"
    policy: Policy
    seed: int
    bitrate_bps: int
    stuffing_mode: StuffingMode
    trace_sha256: str
    event_count: int
    notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["policy"] = self.policy.value
        data["stuffing_mode"] = self.stuffing_mode.value
        return data

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=True)


def trace_record_to_dict(record: TraceRecord) -> Dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "seq": record.seq,
        "timestamp_ns": record.timestamp_ns,
        "event": record.event.value,
        "msg_uid": record.msg_uid,
        "node_id": record.node_id,
        "can_id": record.can_id,
        "detail": record.detail,
    }


def trace_to_ndjson(records: Iterable[TraceRecord]) -> str:
    """Serialize trace records into canonical deterministic NDJSON."""
    lines: List[str] = []
    for rec in records:
        payload = trace_record_to_dict(rec)
        lines.append(json.dumps(payload, separators=(",", ":"), sort_keys=True))
    return ("\n".join(lines) + "\n") if lines else ""


def parse_ndjson_trace(ndjson_text: str) -> List[TraceRecord]:
    """Parse canonical NDJSON back into TraceRecord objects."""
    records: List[TraceRecord] = []
    for line in ndjson_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        raw = json.loads(stripped)
        records.append(
            TraceRecord(
                seq=int(raw["seq"]),
                timestamp_ns=int(raw["timestamp_ns"]),
                event=TraceEventType(raw["event"]),
                msg_uid=str(raw["msg_uid"]),
                node_id=int(raw["node_id"]),
                can_id=int(raw["can_id"]),
                detail=str(raw.get("detail", "")),
            )
        )
    return records


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()

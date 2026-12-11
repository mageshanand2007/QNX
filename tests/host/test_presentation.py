"""Presentation-layer tests: shared data layer, HTTP feed and offline report.

These tests exercise the *real* shared JavaScript under Node, the real HTTP
handlers against a temporary artifact tree, and the real report builder. They
assert data-integrity properties rather than cosmetic ones:

* the decoded bit stream reproduces the traced wire length (cross-checked
  against an independent ISO 11898 stuffing implementation in this file),
* a frame with no measured wire facts is reported as ``NOT MEASURED`` and
  never as zero,
* the guest phase report is only claimed to belong to a run when the run IDs
  match,
* a replaced/truncated trace is refused instead of spliced onto the old bytes,
* the report embeds exactly the bytes the workbench serves, so both front ends
  derive identical metrics.

Nothing here is skipped silently: when Node is unavailable the JS-dependent
tests are marked skipped with an explicit reason, and the Python-side tests
still run.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_report  # noqa: E402
import can_scope  # noqa: E402
import run_manifest as rm  # noqa: E402
from scope_ui import (  # noqa: E402
    ANALYSER_JS, CORE_JS, REPORT_JS, REPORT_SECTIONS_JS, SECTIONS_JS,
    WORKBENCH_JS,
)

HARNESS = Path(__file__).with_name("core_harness.js")


# --------------------------------------------------------------------------
# Node discovery and execution
# --------------------------------------------------------------------------
def _find_node() -> Optional[str]:
    for key in ("NODE_BIN", "NODE"):
        value = os.environ.get(key)
        if value and Path(value).exists():
            return value
    for name in ("node", "node.exe"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        Path.home() / "AppData" / "Local" / "Author Software" / "nvm" / ".nodejs" / "node.exe",
        Path(r"C:\Program Files\nodejs\node.exe"),
        Path(r"C:\nvm4w\nodejs\node.exe"),
        Path("/usr/bin/node"),
        Path("/usr/local/bin/node"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


NODE = _find_node()
requires_node = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")
pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


def run_core(tmp_path: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Run the shared Core layer on ``payload`` and return its metrics."""
    assert NODE is not None
    payload_path = tmp_path / "payload.json"
    payload_path.write_text(json.dumps(payload), encoding="utf-8")
    core_path = tmp_path / "core.js"
    core_path.write_text(CORE_JS, encoding="utf-8")
    proc = subprocess.run(
        [NODE, str(HARNESS), str(payload_path), str(core_path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    assert proc.returncode == 0, f"node failed:\n{proc.stdout}\n{proc.stderr}"
    return json.loads(proc.stdout)


# --------------------------------------------------------------------------
# Independent ISO 11898-1 helpers (deliberately *not* shared with the JS)
# --------------------------------------------------------------------------
def crc15(bits: list[int]) -> int:
    """CRC-15/CAN: poly 0x4599, init 0, MSB-first, no reflection, no xorout."""
    crc = 0
    for bit in bits:
        nxt = ((crc >> 14) & 1) ^ (bit & 1)
        crc = (crc << 1) & 0x7FFF
        if nxt:
            crc ^= 0x4599
    return crc


def stuffed_len(bits: list[int]) -> int:
    """Count bits after inserting one opposite bit after five equal bits."""
    total = 0
    last: Optional[int] = None
    run = 0
    for bit in bits:
        total += 1
        if bit == last:
            run += 1
        else:
            last, run = bit, 1
        if run == 5:
            total += 1
            last, run = (1 - bit), 1
    return total


def frame_raw_bits(can_id: int, dlc: int, data: list[int], *, eff: bool = False,
                   rtr: bool = False) -> list[int]:
    bits = [0]  # SOF
    if not eff:
        bits += [(can_id >> i) & 1 for i in range(10, -1, -1)]
        bits += [1 if rtr else 0, 0, 0]  # RTR, IDE, r0
    else:
        bits += [((can_id >> 18) >> i) & 1 for i in range(10, -1, -1)]
        bits += [1, 1]
        bits += [(can_id >> i) & 1 for i in range(17, -1, -1)]
        bits += [1 if rtr else 0, 0, 0]
    bits += [(min(dlc, 8) >> i) & 1 for i in range(3, -1, -1)]
    if not rtr:
        for byte in data[: min(dlc, 8)]:
            bits += [(byte >> i) & 1 for i in range(7, -1, -1)]
    return bits


def expected_wire_bits(can_id: int, dlc: int, data: list[int]) -> tuple[int, int]:
    """Return (crc15, total_wire_bits) computed independently of the JS."""
    raw = frame_raw_bits(can_id, dlc, data)
    crc = crc15(raw)
    crc_bits = [(crc >> i) & 1 for i in range(14, -1, -1)]
    total = stuffed_len(raw + crc_bits) + 1 + 1 + 1 + 7  # CRC-D, ACK, ACK-D, EOF
    return crc, total


def test_crc15_reference_value() -> None:
    """The catalogue check value for CRC-15/CAN is 0x059E for b"123456789"."""
    bits: list[int] = []
    for byte in b"123456789":
        bits += [(byte >> i) & 1 for i in range(7, -1, -1)]
    assert crc15(bits) == 0x059E


# --------------------------------------------------------------------------
# Synthetic artifacts
# --------------------------------------------------------------------------
BIT_TIME_NS = 50_000
BITRATE = 20_000

FRAME_SPECS = [
    {"node": "0", "id": 0x400, "dlc": 8, "data": [0, 1, 2, 3, 4, 5, 6, 7]},
    {"node": "bg", "id": 0x300, "dlc": 2, "data": [0xAA, 0x55]},
    {"node": "0", "id": 0x050, "dlc": 0, "data": []},
]


def build_trace(*, with_wire: bool = True) -> tuple[str, list[Dict[str, Any]]]:
    """A small but schema-faithful trace; wire facts are computed, not faked."""
    lines = [json.dumps({"ev": "meta", "bitrate_bps": BITRATE, "bit_time_ns": BIT_TIME_NS})]
    t = 1_000_000
    expected = []
    for spec in FRAME_SPECS:
        crc, wire = expected_wire_bits(spec["id"], spec["dlc"], spec["data"])
        lines.append(json.dumps({
            "ev": "hw_load", "t_ns": t, "node": spec["node"], "id": spec["id"],
            "dlc": spec["dlc"], "data": spec["data"],
        }))
        lines.append(json.dumps({
            "ev": "arb_start", "t_ns": t, "node": spec["node"], "id": spec["id"],
            "dlc": spec["dlc"],
        }))
        end = t + wire * BIT_TIME_NS
        done: Dict[str, Any] = {
            "ev": "tx_done", "t_ns": end, "node": spec["node"], "id": spec["id"],
            "dlc": spec["dlc"],
        }
        if with_wire:
            done.update({"wire_bits": wire, "crc15": crc, "ack": 1})
        lines.append(json.dumps(done))
        expected.append({"id": spec["id"], "crc": crc, "wire": wire,
                         "node": spec["node"], "dlc": spec["dlc"]})
        t = end + 100_000
    return "\n".join(lines) + "\n", expected


def phase_payload(run_id: Optional[str], bitrate: int = BITRATE) -> Dict[str, Any]:
    def block(latency: int, abort_req: int, abort_late: int) -> Dict[str, Any]:
        return {
            "tx_order": [0x400, 0x050],
            "urgent_lat_us": latency,
            "driver_stats": {"enqueued": 2, "tx": 2, "abort_req": abort_req,
                             "abort_ok": 0, "abort_late": abort_late},
            "summary": {"tx_frames": 2, "elapsed_us": 1000, "tx_irqs": 2},
        }
    data: Dict[str, Any] = {
        "bitrate": bitrate,
        "phases": {
            "FIFO": block(500, 0, 0),
            "PRIO": block(300, 0, 0),
            "PRIO_ABORT": block(250, 1, 1),
        },
    }
    if run_id is not None:
        data["run_id"] = run_id
    return data


def make_manifest(root: Path, run_id: str) -> Dict[str, Any]:
    manifest = rm.base_manifest("qemu", run_id=run_id, status="complete",
                                lifecycle="complete", command=["test"],
                                config={"bitrate_bps": BITRATE})
    rm.complete_manifest(root, manifest, "qemu", duration_s=1.0)
    rm.write_manifest(root / rm.MANIFEST_PATHS["qemu"], manifest)
    return manifest


@pytest.fixture()
def bench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temporary artifact tree wired into the real server module."""
    qnx = tmp_path / "build" / "qnx"
    qnx.mkdir(parents=True)
    trace_text, _ = build_trace()
    (qnx / rm.TRACE_PATHS["qemu"].name).write_text(trace_text, encoding="utf-8")
    (qnx / rm.PHASE_PATHS["qemu"].name).write_text(
        json.dumps(phase_payload("run-A")), encoding="utf-8")
    monkeypatch.setattr(can_scope, "ROOT", tmp_path)
    can_scope._STATE_CACHE.update(sig=None, at=0.0, value=None)
    return tmp_path


@pytest.fixture()
def server(bench: Path):
    srv = can_scope.make_server("127.0.0.1", 0, "qemu")
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        yield base
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


def http_get(url: str) -> tuple[int, Dict[str, str], bytes]:
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


# --------------------------------------------------------------------------
# Shared data layer
# --------------------------------------------------------------------------
@requires_node
def test_core_reproduces_traced_wire_length(tmp_path: Path) -> None:
    trace, expected = build_trace()
    out = run_core(tmp_path, {"trace": trace, "phases": None, "manifest": None,
                              "state": {"kind": "qemu"}})
    m = out["metrics"]
    assert m["frameCount"] == len(expected) == 3
    assert m["completed"] == 3
    assert m["withWire"] == 3
    assert m["decodedMatch"] == 3, "the decoder must reproduce wire_bits"
    assert m["ackDominant"] == 3 and m["ackRecessive"] == 0
    assert m["maxTimingDeviationNs"] == 0
    assert m["bitTimeNs"] == BIT_TIME_NS
    for frame, want in zip(m["frames"], expected):
        assert frame["id"] == want["id"]
        assert frame["crc"] == want["crc"]
        assert frame["wire"] == want["wire"]
        # The JS bit-stream length must equal the independent Python count.
        assert frame["stream"] == want["wire"]
    statuses = {c["id"]: c["status"] for c in m["checks"]}
    assert statuses["crc-decode"] == "PASS"
    assert statuses["wire-facts"] == "PASS"
    assert statuses["timing"] == "PASS"


@requires_node
def test_core_does_not_invent_wire_facts(tmp_path: Path) -> None:
    trace, _ = build_trace(with_wire=False)
    out = run_core(tmp_path, {"trace": trace, "phases": None, "manifest": None,
                              "state": {"kind": "qemu"}})
    m = out["metrics"]
    assert m["completed"] == 3
    assert m["withWire"] == 0
    assert m["decodedMatch"] == 0
    for frame in m["frames"]:
        assert frame["wire"] is None
        assert frame["crc"] is None
        assert frame["ack"] is None
    statuses = {c["id"]: c["status"] for c in m["checks"]}
    assert statuses["wire-facts"] == "NOT MEASURED"
    assert statuses["crc-decode"] == "NOT MEASURED"
    assert statuses["ack"] == "NOT MEASURED"
    assert statuses["timing"] == "NOT AVAILABLE"


@requires_node
def test_core_pairs_phase_report_by_run_id(tmp_path: Path) -> None:
    trace, _ = build_trace()
    manifest = {"run_id": "run-A", "status": "complete", "artifacts": {}}

    same = run_core(tmp_path, {"trace": trace, "phases": phase_payload("run-A"),
                               "manifest": manifest, "state": {"kind": "qemu"}})
    pairing = next(c for c in same["metrics"]["checks"] if c["id"] == "phase-pairing")
    assert pairing["status"] == "PASS"
    assert same["metrics"]["phasesComparable"] is True
    assert [r["urgentUs"] for r in same["metrics"]["phaseRows"]] == [500, 300, 250]

    other = run_core(tmp_path, {"trace": trace, "phases": phase_payload("run-B"),
                                "manifest": manifest, "state": {"kind": "qemu"}})
    pairing = next(c for c in other["metrics"]["checks"] if c["id"] == "phase-pairing")
    assert pairing["status"] == "FAIL"

    missing = run_core(tmp_path, {"trace": trace, "phases": phase_payload(None),
                                  "manifest": manifest, "state": {"kind": "qemu"}})
    pairing = next(c for c in missing["metrics"]["checks"] if c["id"] == "phase-pairing")
    assert pairing["status"] == "NOT AVAILABLE"

    mismatched = run_core(tmp_path, {"trace": trace,
                                     "phases": phase_payload("run-A", bitrate=123),
                                     "manifest": manifest, "state": {"kind": "qemu"}})
    assert mismatched["metrics"]["phasesComparable"] is False
    assert "bit rate" in mismatched["metrics"]["phaseReason"]


@requires_node
def test_core_absent_artifact_is_explicit(tmp_path: Path) -> None:
    out = run_core(tmp_path, {"trace": "", "phases": None, "manifest": None,
                              "state": {"kind": "qemu", "trace": {"exists": False}}})
    m = out["metrics"]
    assert m["rows"] == 0 and m["frameCount"] == 0
    statuses = {c["id"]: c["status"] for c in m["checks"]}
    assert statuses["trace-parse"] == "NOT AVAILABLE"
    assert statuses["frames"] == "NOT MEASURED"
    assert statuses["artifact-hash"] == "NOT AVAILABLE"


@requires_node
def test_shared_js_modules_parse(tmp_path: Path) -> None:
    modules = {
        "core": CORE_JS, "analyser": ANALYSER_JS, "sections": SECTIONS_JS,
        "report": REPORT_SECTIONS_JS, "boot_report": REPORT_JS,
        "boot_workbench": WORKBENCH_JS.replace("__KIND__", '"sim"')
                                       .replace("__PHASES_URL__", '""'),
    }
    for name, source in modules.items():
        path = tmp_path / f"{name}.js"
        path.write_text(source, encoding="utf-8")
        proc = subprocess.run([NODE, "--check", str(path)], capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        assert proc.returncode == 0, f"{name}.js: {proc.stderr}"


@requires_node
def test_front_ends_call_only_exported_apis(tmp_path: Path) -> None:
    """A typo like ``Core.fmtBitrate`` kills a boot script silently.

    The modules are evaluated for their real exports, then every call site in
    the workbench, report and section renderers is checked against them.
    """
    module_sources = {
        "core.js": CORE_JS,
        "analyser.js": ANALYSER_JS,
        "sections.js": SECTIONS_JS,
        "report.js": REPORT_SECTIONS_JS,
    }
    written = []
    for name, source in module_sources.items():
        path = tmp_path / name
        path.write_text(source, encoding="utf-8")
        written.append(str(path))

    call_sites = [SCRIPTS / name for name in
                  ("ui_boot.py", "ui_sections.py", "ui_report.py", "ui_analyser.py")]
    modules_json = tmp_path / "modules.json"
    sources_json = tmp_path / "sources.json"
    modules_json.write_text(json.dumps(written), encoding="utf-8")
    sources_json.write_text(json.dumps([str(p) for p in call_sites]), encoding="utf-8")

    proc = subprocess.run(
        [NODE, str(Path(__file__).with_name("api_contract.js")),
         str(modules_json), str(sources_json)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["unknown"] == [], result["unknown"]
    assert set(result["exports"]) >= {"Core", "Scope", "Render", "Report"}
    assert "assemble" in result["exports"]["Core"]
    assert "mountAnalyser" in result["exports"]["Render"]


# --------------------------------------------------------------------------
# HTTP feed
# --------------------------------------------------------------------------
def test_workbench_page_is_self_contained(server: str) -> None:
    status, headers, body = http_get(server + "/")
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    html = body.decode("utf-8")
    assert '<canvas id="cv">' in html
    assert "var Core" in html and "var Scope" in html and "var Render" in html
    assert 'var KIND = "qemu"' in html
    assert "http://" not in html and "https://" not in html
    assert "<link" not in html


def test_trace_is_served_incrementally(server: str, bench: Path) -> None:
    trace_path = bench / rm.TRACE_PATHS["qemu"]
    raw = trace_path.read_bytes()

    status, headers, body = http_get(server + "/api/trace?kind=qemu&offset=0")
    assert status == 200
    assert body == raw
    assert int(headers["X-Offset"]) == len(raw)
    assert int(headers["X-Size"]) == len(raw)

    status, headers, body = http_get(
        server + f"/api/trace?kind=qemu&offset={len(raw)}")
    assert status == 200 and body == b""
    assert int(headers["X-Offset"]) == len(raw)

    cut = len(raw) // 2
    status, headers, body = http_get(server + f"/api/trace?kind=qemu&offset={cut}")
    assert status == 200 and body == raw[cut:]


def test_replaced_trace_is_refused(server: str, bench: Path) -> None:
    trace_path = bench / rm.TRACE_PATHS["qemu"]
    size = trace_path.stat().st_size
    status, _, _ = http_get(server + f"/api/trace?kind=qemu&offset={size + 10}")
    assert status == 409

    make_manifest(bench, "run-new")
    status, headers, _ = http_get(server + "/api/trace?kind=qemu&offset=0&run=run-old")
    assert status == 409
    assert headers["X-Run-Id"] == "run-new"

    status, headers, _ = http_get(server + "/api/trace?kind=qemu&offset=0&run=run-new")
    assert status == 200


def test_state_reports_lifecycle_and_digests(server: str, bench: Path) -> None:
    status, _, body = http_get(server + "/api/state?kind=qemu")
    assert status == 200
    state = json.loads(body)
    assert state["manifest"] is None
    assert state["trace"]["exists"] is True
    assert state["trace_matches_manifest"] is None
    assert state["stale"] is False
    assert state["phases_run_id"] == "run-A"

    make_manifest(bench, "run-A")
    status, _, body = http_get(server + "/api/state?kind=qemu")
    state = json.loads(body)
    assert state["manifest"]["run_id"] == "run-A"
    assert state["manifest"]["status"] == "complete"
    assert state["trace_matches_manifest"] is True
    assert state["stale"] is False
    recorded = state["manifest"]["artifacts"]["trace"]["sha256"]
    assert recorded == state["trace"]["sha256"]

    # Replacing the bytes must flip the digest check, not be ignored.
    (bench / rm.TRACE_PATHS["qemu"]).write_text(
        (bench / rm.TRACE_PATHS["qemu"]).read_text(encoding="utf-8") + "\n",
        encoding="utf-8")
    status, _, body = http_get(server + "/api/state?kind=qemu")
    state = json.loads(body)
    assert state["trace_matches_manifest"] is False
    assert state["stale"] is True


def test_phase_endpoint_and_404(server: str) -> None:
    status, headers, body = http_get(server + "/api/phases?kind=qemu")
    assert status == 200
    assert headers["X-Run-Id"] == "run-A"
    assert json.loads(body)["phases"]["PRIO_ABORT"]["urgent_lat_us"] == 250

    status, _, _ = http_get(server + "/api/phases?kind=sim")
    assert status == 404

    status, _, _ = http_get(server + "/api/trace?kind=qemu&offset=abc")
    assert status == 400


# --------------------------------------------------------------------------
# Offline report
# --------------------------------------------------------------------------
def test_report_is_offline_and_embeds_exact_bytes(bench: Path) -> None:
    artifacts = build_report.collect_artifacts(bench, "qemu")
    html = build_report.build_document(artifacts)

    assert "http://" not in html and "https://" not in html
    assert "<link" not in html and "@import" not in html
    assert "fetch(" not in html
    assert 'id="toc"' in html and 'id="sections"' in html

    match = re.search(r"/\*ART_BEGIN\*/(.*?)/\*ART_END\*/", html, re.S)
    assert match is not None, "the report must embed its payload"
    embedded = json.loads(match.group(1))

    assert embedded["trace"] == (bench / rm.TRACE_PATHS["qemu"]).read_text(encoding="utf-8")
    assert embedded["phases"]["bitrate"] == BITRATE
    state = rm.collect_state(bench, "qemu")
    assert embedded["state"]["trace"]["sha256"] == state["trace"]["sha256"]


@requires_node
def test_report_and_workbench_derive_identical_metrics(bench: Path, server: str) -> None:
    make_manifest(bench, "run-A")
    report_artifacts = build_report.collect_artifacts(bench, "qemu")
    html = build_report.build_document(report_artifacts)
    embedded = json.loads(re.search(r"/\*ART_BEGIN\*/(.*?)/\*ART_END\*/", html, re.S).group(1))

    status, _, body = http_get(server + "/api/state?kind=qemu")
    assert status == 200
    state = json.loads(body)
    assert state["manifest"]["run_id"] == "run-A"
    status, _, body = http_get(server + "/api/trace?kind=qemu&offset=0")
    assert status == 200
    workbench = {
        "trace": body.decode("utf-8"),
        "phases": json.loads(http_get(server + "/api/phases?kind=qemu")[2]),
        "manifest": state["manifest"],
        "state": state,
        "kind": "qemu",
    }

    report_out = run_core(bench, embedded)
    bench_out = run_core(bench, workbench)
    assert report_out["digest"] == bench_out["digest"]
    assert report_out["metrics"]["checkSummary"] == bench_out["metrics"]["checkSummary"]
    statuses = {c["id"]: c["status"] for c in report_out["metrics"]["checks"]}
    assert statuses["phase-pairing"] == "PASS"
    assert statuses["artifact-hash"] == "PASS"


def test_empty_feed_is_reported_absent(tmp_path: Path) -> None:
    (tmp_path / "build" / "qnx").mkdir(parents=True)
    artifacts = build_report.collect_artifacts(tmp_path, "qemu")
    assert artifacts["trace"] == ""
    assert artifacts["manifest"] is None
    assert artifacts["state"]["trace"]["exists"] is False
    assert artifacts["state"]["determinism"]["available"] is False

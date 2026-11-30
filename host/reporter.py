"""Offline CSV & HTML engineering comparison reporter (E7)."""

from __future__ import annotations

import csv
import html
from pathlib import Path
from typing import Dict, List

from refmodel.simulator import Policy

from .oracle import ReplayResult
from .verdict import PolicyVerdict


def write_csv_summary(
    path: Path,
    replays: Dict[Policy, ReplayResult],
    verdicts: Dict[Policy, PolicyVerdict],
) -> None:
    """Write derived tabular comparison CSV (trace remains source of truth)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "policy",
                "evidence_source",
                "verdict",
                "dut_urgent_response_ns",
                "dut_max_response_ns",
                "aborts_issued",
                "aborts_clean",
                "aborts_late",
                "arb_losses",
                "deadline_misses",
            ]
        )
        for policy, replay in replays.items():
            verdict = verdicts[policy]
            writer.writerow(
                [
                    policy.value,
                    verdict.evidence_source,
                    verdict.status.value,
                    replay.dut_urgent_response_ns if replay.dut_urgent_response_ns is not None else "",
                    replay.dut_max_response_ns,
                    replay.total_aborts_issued,
                    replay.total_aborts_clean,
                    replay.total_aborts_late,
                    replay.total_arb_losses,
                    len(verdict.deadline_misses),
                ]
            )


def write_html_report(
    path: Path,
    replays: Dict[Policy, ReplayResult],
    verdicts: Dict[Policy, PolicyVerdict],
    title: str = "Timed CAN SJA1000 Paired Policy Comparison",
) -> None:
    """Generate a standalone offline HTML report with explicit evidence-source labeling."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sources = sorted({v.evidence_source for v in verdicts.values()})
    is_model_only = any("MODEL_ONLY" in s for s in sources)
    banner = (
        "MODEL-ONLY REFERENCE SIMULATION (Not QNX 8.0 / QEMU Guest Evidence)"
        if is_model_only
        else "QNX 8.0 + QEMU CAMPAIGN EVIDENCE"
    )

    rows: List[str] = []
    for policy, replay in replays.items():
        v = verdicts[policy]
        urgent = (
            f"{replay.dut_urgent_response_ns:,} ns"
            if replay.dut_urgent_response_ns is not None
            else "N/A"
        )
        rows.append(
            "<tr>"
            f"<td>{html.escape(policy.value)}</td>"
            f"<td>{html.escape(v.status.value)}</td>"
            f"<td>{html.escape(urgent)}</td>"
            f"<td>{replay.dut_max_response_ns:,} ns</td>"
            f"<td>{replay.total_aborts_issued}</td>"
            f"<td>{replay.total_aborts_clean}</td>"
            f"<td>{replay.total_aborts_late}</td>"
            f"<td>{replay.total_arb_losses}</td>"
            f"<td>{len(v.deadline_misses)}</td>"
            "</tr>"
        )

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{html.escape(title)}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem; color: #1f2937; }}
  .banner {{ padding: 0.75rem 1rem; border-radius: 6px; background: #fef3c7; border: 1px solid #f59e0b; font-weight: 600; margin-bottom: 1.5rem; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 1rem; }}
  th, td {{ border: 1px solid #d1d5db; padding: 0.5rem 0.75rem; text-align: left; }}
  th {{ background: #f3f4f6; }}
</style>
</head>
<body>
  <h1>{html.escape(title)}</h1>
  <div class="banner">{html.escape(banner)}</div>
  <table>
    <thead>
      <tr>
        <th>Policy</th>
        <th>Verdict</th>
        <th>Urgent DUT Response</th>
        <th>Max DUT Response</th>
        <th>Aborts Issued</th>
        <th>Clean Aborts</th>
        <th>Late Aborts</th>
        <th>Arb Losses</th>
        <th>Deadline Misses</th>
      </tr>
    </thead>
    <tbody>
      {"".join(rows)}
    </tbody>
  </table>
</body>
</html>
"""
    path.write_text(doc, encoding="utf-8")

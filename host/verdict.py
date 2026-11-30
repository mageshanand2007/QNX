"""Evidence verdict classifier (E6)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import List, Optional

from refmodel.simulator import Policy

from .bounds import BoundResult, BoundTier
from .oracle import ReplayResult


class VerdictStatus(str, Enum):
    PASS = "PASS"
    VIOLATION = "VIOLATION"
    INVALID = "INVALID"


@dataclass(frozen=True)
class PolicyVerdict:
    policy: Policy
    status: VerdictStatus
    evidence_source: str
    bound_tier: Optional[BoundTier]
    deadline_misses: List[str]
    bound_breaches: List[str]
    reasons: List[str]
    dut_max_response_ns: int
    dut_urgent_response_ns: Optional[int]


def evaluate_verdict(
    policy: Policy,
    replay: ReplayResult,
    evidence_source: str = "MODEL_ONLY_REFMODEL",
    bounds: Optional[List[BoundResult]] = None,
) -> PolicyVerdict:
    """Classify a run as PASS, VIOLATION, or INVALID without hiding unfavorable outcomes."""
    if not replay.valid:
        return PolicyVerdict(
            policy=policy,
            status=VerdictStatus.INVALID,
            evidence_source=evidence_source,
            bound_tier=bounds[0].tier if bounds else None,
            deadline_misses=[],
            bound_breaches=[],
            reasons=list(replay.errors),
            dut_max_response_ns=replay.dut_max_response_ns,
            dut_urgent_response_ns=replay.dut_urgent_response_ns,
        )

    deadline_misses: List[str] = []
    for uid, obs in sorted(replay.observations.items()):
        if obs.deadline_met is False:
            deadline_misses.append(uid)

    bound_breaches: List[str] = []
    reasons: List[str] = []
    bound_tier = bounds[0].tier if bounds else None

    if bounds:
        bound_by_id = {b.can_id: b for b in bounds if b.applicable and b.wcrt_ns is not None}
        for uid, obs in sorted(replay.observations.items()):
            b = bound_by_id.get(obs.can_id)
            if b is not None and b.wcrt_ns is not None and obs.response_ns > b.wcrt_ns:
                bound_breaches.append(uid)
                reasons.append(
                    f"{uid} response {obs.response_ns} ns exceeded {b.tier.value} bound {b.wcrt_ns} ns"
                )

    if deadline_misses:
        reasons.append(f"{len(deadline_misses)} deadline miss(es): {', '.join(deadline_misses)}")

    status = VerdictStatus.VIOLATION if (deadline_misses or bound_breaches) else VerdictStatus.PASS

    return PolicyVerdict(
        policy=policy,
        status=status,
        evidence_source=evidence_source,
        bound_tier=bound_tier,
        deadline_misses=deadline_misses,
        bound_breaches=bound_breaches,
        reasons=reasons,
        dut_max_response_ns=replay.dut_max_response_ns,
        dut_urgent_response_ns=replay.dut_urgent_response_ns,
    )

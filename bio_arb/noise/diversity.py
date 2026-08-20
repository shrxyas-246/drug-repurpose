"""Evidence-diversity gate.

This is a **hard eligibility gate, not a soft score weight** (build brief s5.4).
A candidate needs at least `min_source_types` distinct source types before it may
surface. Two preprints from the same server are one kind of claim seen twice, not
convergent evidence; a preprint plus a registered trial is convergence.

Demo evidence never counts toward the gate. A judge-triggered injection can move
a real candidate, but it can never manufacture eligibility on its own.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..models import Candidate, Evidence, SourceType


@dataclass
class DiversityResult:
    passed: bool
    n_source_types: int
    source_types: list[SourceType]
    n_venues: int
    reason: str = ""


def evaluate(
    candidate: Candidate,
    evidence_by_id: dict[str, Evidence],
    min_source_types: int = 2,
    count_demo: bool = False,
) -> DiversityResult:
    types = {
        st for st in candidate.source_types if count_demo or st.is_real
    }
    venues = {
        evidence_by_id[eid].venue
        for eid in set(candidate.evidence_ids)
        if eid in evidence_by_id and evidence_by_id[eid].venue
    }
    passed = len(types) >= min_source_types
    reason = (
        ""
        if passed
        else f"only {len(types)} distinct source type(s): "
             f"{sorted(t.value for t in types) or 'none'}"
    )
    return DiversityResult(
        passed=passed,
        n_source_types=len(types),
        source_types=sorted(types, key=lambda t: t.value),
        n_venues=len(venues),
        reason=reason,
    )

"""Stance detection (lite): does a document support or contradict the pair?

This is a **rule-based heuristic, not a trained classifier**, and it is labelled
as such everywhere it surfaces. It looks for negative-result cue phrases in the
neighbourhood of the drug and disease mentions inside one document.

It is deliberately conservative: a document counts as contradicting only when a
cue sits near a mention of *both* members of the pair, or in the title. The cost
of a false "contradicting" label is a suppressed real signal, which is the
expensive error for a radar.
"""
from __future__ import annotations

from ..models import Candidate, Evidence, Stance
from ..normalize.ambiguity import CONTRADICTION_CUES, window_has_cue


def document_stance(candidate: Candidate, evidence: Evidence) -> Stance:
    text = evidence.text
    drug_spans = [
        (m.start, m.end) for m in evidence.mentions
        if m.entity.id == candidate.drug.id and m.start >= 0
    ]
    disease_spans = [
        (m.start, m.end) for m in evidence.mentions
        if m.entity.id == candidate.disease.id and m.start >= 0
    ]

    # a negated mention of either member is already a negative reading
    negated = any(
        m.negated for m in evidence.mentions
        if m.entity.id in (candidate.drug.id, candidate.disease.id)
    )

    drug_cue = any(window_has_cue(text, s, e, CONTRADICTION_CUES) for s, e in drug_spans)
    disease_cue = any(
        window_has_cue(text, s, e, CONTRADICTION_CUES) for s, e in disease_spans
    )

    if (drug_cue and disease_cue) or negated:
        return Stance.CONTRADICTING
    if drug_cue or disease_cue:
        return Stance.NEUTRAL
    return Stance.SUPPORTING


def contradiction_fraction(
    candidate: Candidate, docs: list[Evidence]
) -> tuple[float, int]:
    """Share of the pair's documents that read as contradicting."""
    if not docs:
        return 0.0, 0
    n_contra = sum(
        1 for ev in docs if document_stance(candidate, ev) is Stance.CONTRADICTING
    )
    return n_contra / len(docs), n_contra

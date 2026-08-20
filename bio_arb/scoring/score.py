"""The triage score.

    Novelty + Biological Relevance + Evidence Diversity + Recency/Velocity
    + Clinical Momentum - Contradictory Evidence

This is a **signal / triage score, not a probability and not a medical claim.**
It ranks what a human should look at first. It has not been calibrated against
outcome data, and until the backtest says otherwise, no probabilistic reading of
it is supported.

Every component is:
  * bounded to [0, 100];
  * a stated function of stated inputs - no magic constants without a comment;
  * deterministic: identical inputs give an identical score;
  * recorded in ScoreBreakdown, so any surfaced number can be taken apart.

Saturating curves are written as 100 * (1 - exp(-x / s)). The scale s is the
value of x at which the component reaches ~63 of 100. Using a saturating curve
rather than a linear one matters: the difference between one and three
supporting documents is large, the difference between eleven and thirteen is
not, and a linear score would let bulk overwhelm quality.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone

from ..config import ScoreWeights, Settings
from ..models import (
    Candidate,
    EntityKind,
    Evidence,
    ScoreBreakdown,
    SourceType,
)
from ..noise.stance import contradiction_fraction
from ..noise.fdr import effective_evidence_count
from .decay import age_days, decay_weight, decayed_mass, growth_ratio


def saturate(x: float, scale: float) -> float:
    """0..100, reaching ~63 at x == scale. Never exceeds 100."""
    if x <= 0:
        return 0.0
    return 100.0 * (1.0 - math.exp(-x / max(scale, 1e-9)))


@dataclass
class ScoringContext:
    """Everything the scorer needs that is not the candidate itself."""

    evidence_by_id: dict[str, Evidence]
    genes_by_entity: dict[str, set[str]]     # entity id -> gene ids seen with it
    as_of: datetime
    settings: Settings

    @classmethod
    def build(
        cls,
        evidence_by_id: dict[str, Evidence],
        as_of: datetime | None,
        settings: Settings,
    ) -> "ScoringContext":
        """Index which genes are discussed alongside each drug and disease.

        This is what makes "biological relevance" mean something beyond
        co-mention: a drug and a disease that share molecular vocabulary have a
        mechanistic story, one that shares none has a coincidence.
        """
        genes: dict[str, set[str]] = {}
        for ev in evidence_by_id.values():
            gene_ids = {
                m.entity.id for m in ev.mentions
                if m.entity.kind is EntityKind.GENE and not m.negated
            }
            if not gene_ids:
                continue
            for m in ev.mentions:
                if m.entity.kind in (EntityKind.DRUG, EntityKind.DISEASE) and not m.negated:
                    genes.setdefault(m.entity.id, set()).update(gene_ids)
        return cls(
            evidence_by_id=evidence_by_id,
            genes_by_entity=genes,
            as_of=as_of or datetime.now(timezone.utc),
            settings=settings,
        )


class Scorer:
    def __init__(self, ctx: ScoringContext) -> None:
        self.ctx = ctx
        self.settings = ctx.settings
        self.weights: ScoreWeights = ctx.settings.weights

    # -- components ---------------------------------------------------------

    def novelty(self, candidate: Candidate, docs: list[Evidence]) -> tuple[float, str]:
        """New pairings score high; long-established co-mention scores low.

        Two factors, multiplied:
          * how recently the pair was first seen at all (half-life 2 years);
          * how thin the accumulated literature is - a pair with 200 documents
            behind it is a research field, not an emerging signal.
        """
        if candidate.first_seen_at is None:
            return 0.0, "no first-seen date"
        first_age = age_days(candidate.first_seen_at, self.ctx.as_of)
        freshness = decay_weight(first_age, half_life_days=730.0)
        volume = len({d.evidence_id for d in docs})
        # log damping: 1 doc -> 1.0, 10 docs -> ~0.5, 100 docs -> ~0.33
        thinness = 1.0 / (1.0 + math.log10(max(volume, 1)))
        value = 100.0 * freshness * thinness
        return value, (
            f"first seen {first_age:.0f}d ago (freshness {freshness:.2f}) x "
            f"thinness {thinness:.2f} over {volume} document(s)"
        )

    def biological_relevance(
        self, candidate: Candidate, docs: list[Evidence]
    ) -> tuple[float, str]:
        """Shared molecular vocabulary between the drug and the disease."""
        genes_in_pair: set[str] = set()
        for ev in docs:
            genes_in_pair.update(
                m.entity.id for m in ev.mentions
                if m.entity.kind is EntityKind.GENE and not m.negated
            )
        drug_genes = self.ctx.genes_by_entity.get(candidate.drug.id, set())
        disease_genes = self.ctx.genes_by_entity.get(candidate.disease.id, set())
        shared = drug_genes & disease_genes

        # direct co-mention in the pair's own evidence is worth more than a
        # corpus-level shared vocabulary, hence the 0.7 / 0.3 split
        strength = 0.7 * len(genes_in_pair) + 0.3 * len(shared)
        value = saturate(strength, scale=3.0)
        return value, (
            f"{len(genes_in_pair)} gene(s) in the pair's own evidence, "
            f"{len(shared)} shared between drug and disease corpora"
        )

    def evidence_diversity(
        self, candidate: Candidate, docs: list[Evidence]
    ) -> tuple[float, str]:
        """Breadth of source types and venues. The hard gate is separate."""
        types = {ev.source_type for ev in docs if ev.source_type.is_real}
        venues = {ev.venue for ev in docs if ev.venue}
        # three real source types is full marks on the type axis
        type_score = 60.0 * min(1.0, len(types) / 3.0)
        venue_score = 40.0 * min(1.0, len(venues) / 4.0)
        return type_score + venue_score, (
            f"{len(types)} source type(s), {len(venues)} venue(s)"
        )

    def recency_velocity(
        self, candidate: Candidate, docs: list[Evidence]
    ) -> tuple[float, str]:
        """Live evidence mass and whether it is accelerating.

        Mass is discounted by independence: five papers from one laboratory are
        not five observations.
        """
        dates = [ev.published_at for ev in docs]
        independence = effective_evidence_count(docs)
        mass = decayed_mass(dates, self.ctx.as_of, self.settings.decay_half_life_days)
        mass *= independence.weight
        growth = growth_ratio(dates, self.ctx.as_of, self.settings.velocity_window_days)

        mass_score = saturate(mass, scale=2.0)
        # a doubling of output between windows is full marks on the growth axis
        growth_score = 100.0 * min(1.0, math.log2(max(growth, 1e-9)) / 1.0) if growth > 1 else 0.0
        value = 0.6 * mass_score + 0.4 * growth_score
        return value, (
            f"decayed mass {mass:.2f} (independence weight {independence.weight:.2f}), "
            f"growth {growth:.2f}x"
        )

    def clinical_momentum(
        self, candidate: Candidate, docs: list[Evidence]
    ) -> tuple[float, str]:
        """Registered trials, weighted by the furthest phase reached."""
        trials = [ev for ev in docs if ev.source_type is SourceType.TRIAL]
        if not trials:
            return 0.0, "no registered trials"
        max_phase = max(int(ev.meta.get("phase_rank", 0)) for ev in trials)
        phase_score = 60.0 * (max_phase / 5.0)          # phase 4 == full marks
        count_score = 40.0 * min(1.0, len(trials) / 3.0)
        return phase_score + count_score, (
            f"{len(trials)} trial(s), furthest phase rank {max_phase}/5"
        )

    def contradiction(self, candidate: Candidate, docs: list[Evidence]) -> tuple[float, str]:
        """Share of the evidence that reads as negative for this pair."""
        fraction, n_contra = contradiction_fraction(candidate, docs)
        return 100.0 * fraction, f"{n_contra}/{len(docs)} document(s) read as contradicting"

    # -- total --------------------------------------------------------------

    def score(self, candidate: Candidate) -> ScoreBreakdown:
        docs = [
            self.ctx.evidence_by_id[eid]
            for eid in dict.fromkeys(candidate.evidence_ids)
            if eid in self.ctx.evidence_by_id
        ]
        w = self.weights
        notes: list[str] = []

        novelty, n1 = self.novelty(candidate, docs)
        bio, n2 = self.biological_relevance(candidate, docs)
        diversity, n3 = self.evidence_diversity(candidate, docs)
        velocity, n4 = self.recency_velocity(candidate, docs)
        momentum, n5 = self.clinical_momentum(candidate, docs)
        penalty, n6 = self.contradiction(candidate, docs)

        notes.extend(
            [
                f"novelty: {n1}",
                f"biological relevance: {n2}",
                f"evidence diversity: {n3}",
                f"recency/velocity: {n4}",
                f"clinical momentum: {n5}",
                f"contradiction: {n6}",
            ]
        )

        weighted = (
            w.novelty * novelty
            + w.biological_relevance * bio
            + w.evidence_diversity * diversity
            + w.recency_velocity * velocity
            + w.clinical_momentum * momentum
        ) / max(w.positive_sum(), 1e-9)

        # contradiction is a multiplicative discount, so a heavily contradicted
        # pair cannot ride a high novelty score to the top of the list
        total = weighted * (1.0 - w.contradiction * (penalty / 100.0))
        total = max(0.0, min(100.0, total))

        return ScoreBreakdown(
            novelty=novelty,
            biological_relevance=bio,
            evidence_diversity=diversity,
            recency_velocity=velocity,
            clinical_momentum=momentum,
            contradiction_penalty=penalty,
            total=total,
            weights={
                "novelty": w.novelty,
                "biological_relevance": w.biological_relevance,
                "evidence_diversity": w.evidence_diversity,
                "recency_velocity": w.recency_velocity,
                "clinical_momentum": w.clinical_momentum,
                "contradiction": w.contradiction,
            },
            notes=notes,
        )

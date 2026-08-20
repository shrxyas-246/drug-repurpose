"""The detector, end to end.

    evidence -> normalise -> candidates -> known-filter -> focused refetch
             -> enrichment -> diversity gate -> score -> signals

Every stage records what it removed, and the run returns a `Funnel`. There is no
way to get signals out of this module without also getting the denominator: the
brief calls demoing successes without it the most dangerous credibility hole, so
the API makes it structurally awkward to do.

Filter order is chosen, not accidental:
  1. known-relationship     - free and removes the largest block of pairs, so it
     runs before anything that costs a network request;
  2. focused second pass    - fetch the real evidence for the surviving pairs
     (see ingest/pair_focus.py); everything downstream then measures a real
     evidence set rather than a thin sample of one;
  3. minimum co-occurrence  - one co-mention is never a signal, and testing it
     would only inflate the multiple-testing burden for everything else;
  4. diversity gate         - hard eligibility, and free: it reads the corpus
     we already hold. Running it before the statistical test is a deliberate
     reordering. Both are hard gates, so the surfaced set is identical either
     way, but testing only eligible pairs cuts hundreds of network counts per
     run AND shrinks the multiple-testing burden, which makes the surviving
     q-values stronger rather than weaker;
  5. enrichment (+ FDR)     - the statistical test. BH is applied over exactly
     the pairs tested, which is what the correction requires;
  6. score threshold        - ranking.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from .candidates.generate import CorpusIndex, GenerationStats, generate
from .config import SETTINGS, Settings
from .events import BUS, EventBus, EventType
from .models import (
    Candidate,
    EnrichmentStat,
    Evidence,
    Funnel,
    Signal,
    SignalStatus,
)
from .ingest.pair_focus import PairFocusedSweep
from .noise import diversity as diversity_mod
from .noise.enrichment import Background, LocalCorpusBackground, enrichment_for
from .noise.fdr import benjamini_hochberg
from .noise.known import KnownFilter
from .normalize.normalizer import Normalizer
from .scoring.score import Scorer, ScoringContext


@dataclass
class RunResult:
    signals: list[Signal]                      # surfaced only, ranked
    all_signals: list[Signal]                  # including every suppression
    funnel: Funnel
    generation: GenerationStats
    index: CorpusIndex
    as_of: datetime
    settings_snapshot: dict = field(default_factory=dict)
    known_provider_counts: dict[str, int] = field(default_factory=dict)
    suppression_metrics: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def by_pair(self, drug_id: str, disease_id: str) -> Signal | None:
        target = f"{drug_id}|{disease_id}"
        for s in self.all_signals:
            if s.pair_id == target:
                return s
        return None

    def rank_of(self, signal: Signal) -> int | None:
        """1-based rank among surfaced signals."""
        for i, s in enumerate(self.signals, 1):
            if s.signal_id == signal.signal_id:
                return i
        return None

    def report(self) -> str:
        lines = [
            f"Run as of {self.as_of.date()}",
            self.funnel.render(),
            f"  known-filter providers     : {self.known_provider_counts or 'none fired'}",
            f"  known-filter sources       : "
            f"{self.suppression_metrics.get('known_filter', {}).get('by_reference_source', {}) or '-'}",
        ]
        if self.notes:
            lines.append("  notes: " + "; ".join(self.notes))
        return "\n".join(lines)


class Pipeline:
    def __init__(
        self,
        normalizer: Normalizer,
        known_filter: KnownFilter,
        settings: Settings | None = None,
        bus: EventBus | None = None,
    ) -> None:
        self.normalizer = normalizer
        self.known_filter = known_filter
        self.settings = settings or SETTINGS
        self.bus = bus or BUS

    # ----------------------------------------------------------------- run --

    def run(
        self,
        evidence: list[Evidence],
        as_of: datetime | None = None,
        background: Background | None = None,
        already_normalized: bool = False,
        focus: "PairFocusedSweep | None" = None,
        max_focus_pairs: int = 40,
    ) -> RunResult:
        as_of = as_of or datetime.now(timezone.utc)
        settings = self.settings
        funnel = Funnel(evidence_ingested=len(evidence))
        notes: list[str] = []

        # -- normalise ------------------------------------------------------
        if not already_normalized:
            self.normalizer.annotate_all(evidence)
        funnel.evidence_with_entities = sum(1 for e in evidence if e.mentions)
        self.bus.emit(
            EventType.ENTITY_NORMALIZED,
            documents=len(evidence),
            with_entities=funnel.evidence_with_entities,
            mentions=self.normalizer.stats.mentions,
        )

        # -- candidates (pass 1: drug-anchored sweep) ------------------------
        candidates, index, gen_stats = generate(evidence)
        self.bus.emit(
            EventType.CANDIDATE_CREATED,
            pairs=len(candidates),
            documents_used=gen_stats.documents_used,
            documents_skipped_promiscuous=gen_stats.documents_skipped_promiscuous,
        )

        # -- 1. known-relationship filter ------------------------------------
        # Runs first: it is free, it removes the largest block of pairs, and it
        # keeps the focused fetch from spending requests on settled science.
        known_hits: dict[str, str] = {}
        after_known: list[Candidate] = []
        for cand in candidates.values():
            verdict = self.known_filter.check(cand, as_of)
            if verdict.known:
                known_hits[cand.pair_id] = f"{verdict.provider}: {verdict.detail}"
            else:
                after_known.append(cand)
        if not self.known_filter.usable(as_of):
            notes.append("WARNING: no time-aware known-relationship provider available")

        # -- 2. focused second pass ------------------------------------------
        if focus is not None and after_known:
            ranked = sorted(
                after_known,
                key=lambda c: (-len(set(c.evidence_ids)), c.pair_id),
            )
            extra, focus_report = focus.augment(ranked, as_of=as_of, max_pairs=max_focus_pairs)
            if extra:
                self.normalizer.annotate_all(extra)
                merged = {e.evidence_id: e for e in evidence}
                added = 0
                for e in extra:
                    if e.evidence_id not in merged:
                        merged[e.evidence_id] = e
                        added += 1
                evidence = sorted(merged.values(), key=lambda e: e.published_at)
                notes.append(
                    f"focused pass examined {focus_report.pairs_examined} pair(s) "
                    f"and added {added} document(s)"
                )
                # regenerate over the augmented corpus so counts, first-seen
                # dates and source mixes reflect the real evidence
                candidates, index, gen_stats = generate(evidence)
                # The augmented corpus contains pairs pass 1 never saw, so the
                # known filter has to run again over the new ones rather than
                # simply subtracting the previous hits.
                after_known = []
                for cand in candidates.values():
                    if cand.pair_id in known_hits:
                        continue
                    verdict = self.known_filter.check(cand, as_of)
                    if verdict.known:
                        known_hits[cand.pair_id] = f"{verdict.provider}: {verdict.detail}"
                    else:
                        after_known.append(cand)
                funnel.evidence_ingested = len(evidence)
                funnel.evidence_with_entities = sum(1 for e in evidence if e.mentions)
            for err in focus_report.errors[:3]:
                notes.append(f"focus error: {err}")

        funnel.pairs_evaluated = len(candidates)
        funnel.suppressed_known = len(known_hits)
        funnel.after_known_filter = len(after_known)

        background = background or LocalCorpusBackground(index)

        # -- 3. minimum co-occurrence ----------------------------------------
        survivors: list[Candidate] = []
        thin = 0
        for cand in after_known:
            if len(set(cand.evidence_ids)) >= settings.min_cooccurrence:
                survivors.append(cand)
            else:
                thin += 1
        if thin:
            notes.append(
                f"{thin} pair(s) below min_cooccurrence="
                f"{settings.min_cooccurrence} were not tested"
            )
        after_known = survivors

        # -- 4. hard diversity gate ------------------------------------------
        after_diversity: list[Candidate] = []
        diversity_failures: dict[str, str] = {}
        for cand in after_known:
            result = diversity_mod.evaluate(
                cand, index.evidence_by_id, settings.min_source_types
            )
            if result.passed:
                after_diversity.append(cand)
            else:
                diversity_failures[cand.pair_id] = result.reason
        funnel.suppressed_diversity = len(diversity_failures)
        funnel.after_diversity_gate = len(after_diversity)

        # -- 5. enrichment + FDR --------------------------------------------
        # Each test may cost a network count, so the number of tests is capped.
        # Pairs are ordered by supporting-evidence count, and the cap is reported
        # in the notes: a silently truncated denominator would be a lie.
        tested = sorted(
            after_diversity, key=lambda c: (-len(set(c.evidence_ids)), c.pair_id)
        )
        if len(tested) > settings.max_enrichment_tests:
            notes.append(
                f"enrichment tested the top {settings.max_enrichment_tests} of "
                f"{len(tested)} eligible pairs (max_enrichment_tests)"
            )
            untested = tested[settings.max_enrichment_tests:]
            tested = tested[: settings.max_enrichment_tests]
        else:
            untested = []

        warm = getattr(background, "warm", None)
        if warm is not None:
            warm(tested)

        stats_by_pair: dict[str, EnrichmentStat] = {}
        for cand in tested:
            stats_by_pair[cand.pair_id] = enrichment_for(cand, background)
        if settings.use_fdr and stats_by_pair:
            keys = list(stats_by_pair)
            qs = benjamini_hochberg([stats_by_pair[k].p_value for k in keys])
            for k, q in zip(keys, qs):
                stats_by_pair[k].q_value = q

        after_enrichment: list[Candidate] = []
        enrichment_failures: dict[str, str] = {
            c.pair_id: "not tested: beyond max_enrichment_tests" for c in untested
        }
        for cand in tested:
            stat = stats_by_pair[cand.pair_id]
            reason = self._enrichment_reason(stat, settings)
            if reason:
                enrichment_failures[cand.pair_id] = reason
            else:
                after_enrichment.append(cand)
        funnel.suppressed_enrichment = len(enrichment_failures)
        funnel.after_enrichment = len(after_enrichment)

        # -- 6. score ---------------------------------------------------------
        ctx = ScoringContext.build(index.evidence_by_id, as_of, settings)
        scorer = Scorer(ctx)

        all_signals: list[Signal] = []
        surfaced: list[Signal] = []

        # Scored pool = everything that reached a verdict: the pairs that passed
        # the co-occurrence floor, plus the known-suppressed ones, which stay
        # visible so a reviewer can check what was filtered and why.
        scored_pool = [
            c for c in candidates.values()
            if c.pair_id in known_hits or c in survivors
        ]
        for cand in scored_pool:
            stat = stats_by_pair.get(cand.pair_id)
            breakdown = scorer.score(cand)
            status, reason = self._status_for(
                cand, known_hits, enrichment_failures, diversity_failures, breakdown.total,
                settings,
            )
            signal = Signal(
                drug=cand.drug,
                disease=cand.disease,
                status=status,
                score=breakdown.total,
                breakdown=breakdown,
                enrichment=stat,
                evidence_ids=list(dict.fromkeys(cand.evidence_ids)),
                source_types=sorted(cand.source_types, key=lambda t: t.value),
                first_seen_at=cand.first_seen_at or as_of,
                last_updated_at=cand.last_seen_at or as_of,
                evidence_growth=stat.ratio if stat else 0.0,
                suppression_reason=reason,
            )
            all_signals.append(signal)
            if status is SignalStatus.SURFACED:
                surfaced.append(signal)
                self.bus.emit(EventType.SIGNAL_SURFACED, **signal.to_json())
            else:
                self.bus.emit(
                    EventType.SIGNAL_SUPPRESSED,
                    signal_id=signal.signal_id,
                    drug=signal.drug.name,
                    disease=signal.disease.name,
                    status=status.value,
                    reason=reason,
                )

        funnel.suppressed_score = sum(
            1 for s in all_signals if s.status is SignalStatus.SUPPRESSED_SCORE
        )
        funnel.after_score_threshold = len(surfaced)
        funnel.surfaced = len(surfaced)

        surfaced.sort(key=lambda s: s.score, reverse=True)
        all_signals.sort(key=lambda s: s.score, reverse=True)

        self.bus.emit(EventType.RUN_COMPLETED, **funnel.to_json())

        return RunResult(
            signals=surfaced,
            all_signals=all_signals,
            funnel=funnel,
            generation=gen_stats,
            index=index,
            as_of=as_of,
            settings_snapshot=settings.to_json(),
            known_provider_counts=dict(self.known_filter.counts),
            suppression_metrics=self._suppression_metrics(funnel),
            notes=notes,
        )

    def _suppression_metrics(self, funnel: Funnel) -> dict:
        """One place that answers: how many, and why were the rest dropped."""
        known = self.known_filter.metrics()
        return {
            "candidates_evaluated": funnel.pairs_evaluated,
            "known_relationships_suppressed": funnel.suppressed_known,
            "enrichment_failures": funnel.suppressed_enrichment,
            "diversity_gate_failures": funnel.suppressed_diversity,
            "threshold_failures": funnel.suppressed_score,
            "surfaced_signals": funnel.surfaced,
            "known_filter": known,
        }

    # ------------------------------------------------------------- helpers --

    @staticmethod
    def _enrichment_reason(stat: EnrichmentStat, settings: Settings) -> str:
        if stat.ratio < settings.min_enrichment_ratio:
            return (
                f"enrichment {stat.ratio:.2f}x below "
                f"{settings.min_enrichment_ratio:.2f}x"
            )
        if stat.p_value > settings.max_enrichment_p:
            return f"p={stat.p_value:.3g} above {settings.max_enrichment_p}"
        if settings.use_fdr and stat.q_value > settings.max_enrichment_q:
            return f"q={stat.q_value:.3g} above {settings.max_enrichment_q} (BH)"
        return ""

    @staticmethod
    def _status_for(
        cand: Candidate,
        known_hits: dict[str, str],
        enrichment_failures: dict[str, str],
        diversity_failures: dict[str, str],
        score: float,
        settings: Settings,
    ) -> tuple[SignalStatus, str]:
        pid = cand.pair_id
        if pid in known_hits:
            return SignalStatus.SUPPRESSED_KNOWN, known_hits[pid]
        if pid in diversity_failures:
            return SignalStatus.SUPPRESSED_DIVERSITY, diversity_failures[pid]
        if pid in enrichment_failures:
            return SignalStatus.SUPPRESSED_ENRICHMENT, enrichment_failures[pid]
        if score < settings.surface_threshold:
            return (
                SignalStatus.SUPPRESSED_SCORE,
                f"score {score:.1f} below threshold {settings.surface_threshold}",
            )
        return SignalStatus.SURFACED, ""

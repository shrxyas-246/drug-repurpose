"""Candidate generation, the gates, and the pipeline end to end.

The pipeline tests use synthetic evidence and a fake background so they assert
on *logic*, not on what Europe PMC happened to return today.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from bio_arb.candidates.generate import generate
from bio_arb.config import ScoreWeights, Settings
from bio_arb.events import EventBus, EventType
from bio_arb.models import Candidate, EntityKind, SignalStatus, SourceType
from bio_arb.noise import diversity
from bio_arb.noise.known import CuratedIndications, KnownFilter, TrialDerivedKnown
from bio_arb.noise.stance import document_stance
from bio_arb.models import Stance
from bio_arb.pipeline import Pipeline

from .conftest import MYELOMA, PAH, SILDENAFIL, THALIDOMIDE, FakeBackground, make_evidence

UTC = timezone.utc
NOW = datetime(2024, 1, 1, tzinfo=UTC)


def settings(**over) -> Settings:
    base = Settings(weights=ScoreWeights())
    for k, v in over.items():
        setattr(base, k, v)
    return base


class TestCandidateGeneration:
    def test_pairs_aggregate_across_documents(self, normalizer):
        docs = [
            make_evidence("sildenafil in pulmonary arterial hypertension", source_id="A"),
            make_evidence("sildenafil therapy for pulmonary arterial hypertension",
                          source_id="B"),
        ]
        normalizer.annotate_all(docs)
        cands, index, stats = generate(docs)
        pair = cands[f"{SILDENAFIL.id}|{PAH.id}"]
        assert len(set(pair.evidence_ids)) == 2
        assert index.n_docs == 2
        assert stats.pairs_unique == 1

    def test_promiscuous_document_is_capped(self, lexicon, normalizer):
        """A review naming everything must not manufacture hundreds of pairs."""
        body = " ".join(
            ["sildenafil", "thalidomide"] * 3
            + ["pulmonary arterial hypertension", "multiple myeloma"] * 3
        )
        doc = make_evidence("Repurposing review", body, source_id="REVIEW")
        normalizer.annotate(doc)
        _, _, stats = generate([doc], max_pairs_per_doc=2)
        assert stats.documents_skipped_promiscuous + stats.documents_title_only == 1

    def test_first_and_last_seen_track_the_evidence(self, normalizer):
        old = make_evidence("sildenafil and pulmonary arterial hypertension",
                            days_ago=900, source_id="OLD", now=NOW)
        new = make_evidence("sildenafil for pulmonary arterial hypertension",
                            days_ago=10, source_id="NEW", now=NOW)
        normalizer.annotate_all([old, new])
        cands, _, _ = generate([old, new])
        pair = cands[f"{SILDENAFIL.id}|{PAH.id}"]
        assert pair.first_seen_at == old.published_at
        assert pair.last_seen_at == new.published_at


class TestDiversityGate:
    def _candidate(self, docs) -> Candidate:
        return Candidate(
            drug=SILDENAFIL,
            disease=PAH,
            evidence_ids=[d.evidence_id for d in docs],
            source_types={d.source_type for d in docs},
        )

    def test_two_documents_from_one_source_type_fail(self):
        docs = [
            make_evidence("a", source_id="1", source_type=SourceType.LITERATURE),
            make_evidence("b", source_id="2", source_type=SourceType.LITERATURE),
        ]
        result = diversity.evaluate(
            self._candidate(docs), {d.evidence_id: d for d in docs}, min_source_types=2
        )
        assert not result.passed
        assert "1 distinct source type" in result.reason

    def test_two_distinct_source_types_pass(self):
        docs = [
            make_evidence("a", source_id="1", source_type=SourceType.LITERATURE),
            make_evidence("b", source_id="2", source_type=SourceType.TRIAL),
        ]
        result = diversity.evaluate(
            self._candidate(docs), {d.evidence_id: d for d in docs}, min_source_types=2
        )
        assert result.passed and result.n_source_types == 2

    def test_demo_evidence_cannot_create_eligibility(self):
        """Injected demo evidence must never make a pair eligible on its own."""
        docs = [
            make_evidence("real", source_id="1", source_type=SourceType.LITERATURE),
            make_evidence("injected", source_id="2", source_type=SourceType.DEMO),
        ]
        result = diversity.evaluate(
            self._candidate(docs), {d.evidence_id: d for d in docs}, min_source_types=2
        )
        assert not result.passed


class TestKnownFilterIsTimeAware:
    """The trap: today's knowledge must not suppress a 1998 discovery."""

    def _pair(self) -> Candidate:
        return Candidate(drug=THALIDOMIDE, disease=MYELOMA, evidence_ids=["x", "y"])

    def test_pair_is_not_known_before_its_recognition_year(self, lexicon):
        provider = CuratedIndications(lexicon=lexicon)
        verdict = provider.check(self._pair(), datetime(1998, 12, 31, tzinfo=UTC))
        assert not verdict.known

    def test_pair_is_known_after_its_recognition_year(self, lexicon):
        provider = CuratedIndications(lexicon=lexicon)
        verdict = provider.check(self._pair(), datetime(2010, 1, 1, tzinfo=UTC))
        assert verdict.known and verdict.known_since == 2006

    def test_backtests_exclude_providers_that_cannot_freeze(self, lexicon):
        class NotTimeAware:
            name = "live_only"
            supports_as_of = False

            def check(self, candidate, as_of):
                raise AssertionError("must not be consulted with a cutoff")

        f = KnownFilter(providers=[NotTimeAware(), CuratedIndications(lexicon=lexicon)])
        assert len(f.usable(datetime(2000, 1, 1, tzinfo=UTC))) == 1
        assert len(f.usable(None)) == 2
        assert not f.check(self._pair(), datetime(1998, 1, 1, tzinfo=UTC)).known

    def test_late_phase_trial_marks_a_pair_established(self, normalizer):
        trial = make_evidence(
            "Phase 3 study of sildenafil in pulmonary arterial hypertension",
            source_type=SourceType.TRIAL,
            source_id="NCT999",
            days_ago=400,
            now=NOW,
            meta={"phase_rank": 4, "conditions": ["pulmonary arterial hypertension"],
                  "interventions": ["sildenafil"]},
        )
        normalizer.annotate(trial)
        provider = TrialDerivedKnown([trial])
        pair = Candidate(drug=SILDENAFIL, disease=PAH, evidence_ids=["e"])
        assert provider.check(pair, NOW).known
        # ... but not before that trial was registered
        assert not provider.check(pair, NOW - timedelta(days=500)).known


class TestStance:
    def test_negative_result_reads_as_contradicting(self, normalizer):
        ev = make_evidence(
            "Sildenafil in pulmonary arterial hypertension",
            "The trial found no benefit of sildenafil in pulmonary arterial hypertension.",
        )
        normalizer.annotate(ev)
        pair = Candidate(drug=SILDENAFIL, disease=PAH, evidence_ids=[ev.evidence_id])
        assert document_stance(pair, ev) is Stance.CONTRADICTING

    def test_positive_result_reads_as_supporting(self, normalizer):
        ev = make_evidence(
            "Sildenafil improves outcomes in pulmonary arterial hypertension",
            "Sildenafil significantly improved exercise capacity in pulmonary arterial hypertension.",
        )
        normalizer.annotate(ev)
        pair = Candidate(drug=SILDENAFIL, disease=PAH, evidence_ids=[ev.evidence_id])
        assert document_stance(pair, ev) is Stance.SUPPORTING


class TestPipelineEndToEnd:
    def _corpus(self):
        return [
            make_evidence(
                "sildenafil improves haemodynamics in pulmonary arterial hypertension",
                "Treatment with sildenafil improved outcomes.",
                source_id="LIT1", source_type=SourceType.LITERATURE,
                days_ago=200, venue="Journal A", authors=["Alpha A"],
                institutions=["Alpha University"], now=NOW,
            ),
            make_evidence(
                "A trial of sildenafil in pulmonary arterial hypertension",
                "Conditions and interventions recorded.",
                source_id="NCT1", source_type=SourceType.TRIAL, days_ago=100,
                venue="ClinicalTrials.gov", authors=[], institutions=["Beta Sponsor"],
                meta={"phase_rank": 2, "conditions": ["pulmonary arterial hypertension"],
                      "interventions": ["sildenafil"]}, now=NOW,
            ),
            make_evidence(
                "sildenafil in pulmonary arterial hypertension: a preprint",
                "Further supporting analysis.",
                source_id="PPR1", source_type=SourceType.PREPRINT, days_ago=30,
                venue="preprint server", authors=["Gamma G"],
                institutions=["Gamma Institute"], now=NOW,
            ),
        ]

    def _run(self, normalizer, lexicon, **over):
        docs = self._corpus()
        normalizer.annotate_all(docs)
        bus = EventBus()
        known = KnownFilter(providers=[])          # nothing known, so nothing filtered
        bg = FakeBackground(
            100_000,
            {SILDENAFIL.id: 500, PAH.id: 400},
            {f"{SILDENAFIL.id}|{PAH.id}": 40},
        )
        pipe = Pipeline(normalizer, known, settings=settings(**over), bus=bus)
        return pipe.run(docs, as_of=NOW, background=bg, already_normalized=True), bus

    def test_target_pair_surfaces_and_funnel_is_consistent(self, normalizer, lexicon):
        result, _ = self._run(normalizer, lexicon, surface_threshold=10.0)
        f = result.funnel
        assert f.pairs_evaluated >= 1
        assert f.after_known_filter == f.pairs_evaluated - f.suppressed_known
        assert f.after_diversity_gate == f.after_known_filter - f.suppressed_diversity
        assert f.after_enrichment == f.after_diversity_gate - f.suppressed_enrichment
        assert f.surfaced == len(result.signals)
        assert any(s.disease.id == PAH.id for s in result.signals)

    def test_threshold_suppresses_and_records_the_reason(self, normalizer, lexicon):
        result, _ = self._run(normalizer, lexicon, surface_threshold=99.9)
        assert result.funnel.surfaced == 0
        target = result.by_pair(SILDENAFIL.id, PAH.id)
        assert target.status is SignalStatus.SUPPRESSED_SCORE
        assert "below threshold" in target.suppression_reason

    def test_diversity_gate_blocks_single_source_corpora(self, normalizer, lexicon):
        docs = [
            make_evidence("sildenafil in pulmonary arterial hypertension",
                          source_id=f"L{i}", source_type=SourceType.LITERATURE, now=NOW)
            for i in range(3)
        ]
        normalizer.annotate_all(docs)
        bg = FakeBackground(100_000, {SILDENAFIL.id: 500, PAH.id: 400},
                            {f"{SILDENAFIL.id}|{PAH.id}": 40})
        pipe = Pipeline(normalizer, KnownFilter(providers=[]), settings=settings())
        result = pipe.run(docs, as_of=NOW, background=bg, already_normalized=True)
        assert result.funnel.surfaced == 0
        assert result.by_pair(SILDENAFIL.id, PAH.id).status is (
            SignalStatus.SUPPRESSED_DIVERSITY
        )

    def test_scoring_is_deterministic(self, normalizer, lexicon):
        a, _ = self._run(normalizer, lexicon, surface_threshold=10.0)
        b, _ = self._run(normalizer, lexicon, surface_threshold=10.0)
        assert [s.score for s in a.signals] == [s.score for s in b.signals]

    def test_events_are_emitted_for_the_run(self, normalizer, lexicon):
        _, bus = self._run(normalizer, lexicon, surface_threshold=10.0)
        assert bus.counts.get(EventType.RUN_COMPLETED.value) == 1
        assert bus.counts.get(EventType.SIGNAL_SURFACED.value, 0) >= 1
        assert bus.counts.get(EventType.CANDIDATE_CREATED.value) == 1

    def test_score_breakdown_explains_the_total(self, normalizer, lexicon):
        result, _ = self._run(normalizer, lexicon, surface_threshold=10.0)
        target = result.by_pair(SILDENAFIL.id, PAH.id)
        b = target.breakdown
        assert 0 <= b.total <= 100
        assert b.evidence_diversity > 0          # three source types present
        assert b.clinical_momentum > 0           # a trial is in the corpus
        assert len(b.notes) == 6
        assert target.enrichment.observed == 40  # from the background, not the corpus

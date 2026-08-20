"""Enrichment, multiple-testing correction, decay and independence.

These are the claims the project is not allowed to make loosely, so the tests
check the arithmetic against values computed independently rather than against
whatever the code happens to return.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import pytest
from scipy.stats import hypergeom

from bio_arb.models import Candidate
from bio_arb.noise.enrichment import enrichment_for
from bio_arb.noise.fdr import benjamini_hochberg, effective_evidence_count
from bio_arb.scoring.decay import decay_weight, decayed_mass, growth_ratio

from .conftest import PAH, SILDENAFIL, FakeBackground, make_evidence

UTC = timezone.utc


def candidate(evidence_ids: list[str] | None = None) -> Candidate:
    return Candidate(
        drug=SILDENAFIL, disease=PAH, evidence_ids=evidence_ids or ["a", "b"]
    )


class TestEnrichment:
    def test_expected_and_ratio_match_hand_calculation(self):
        # N=1000, K=100, n=50 -> expected = 100*50/1000 = 5
        bg = FakeBackground(1000, {SILDENAFIL.id: 100, PAH.id: 50}, {"": 0})
        stat = enrichment_for(candidate(), bg, observed=20)
        assert stat.expected == pytest.approx(5.0)
        assert stat.ratio == pytest.approx(4.0)
        assert stat.pmi == pytest.approx(math.log2(4.0))

    def test_p_value_is_hypergeometric_survival(self):
        bg = FakeBackground(1000, {SILDENAFIL.id: 100, PAH.id: 50}, {})
        stat = enrichment_for(candidate(), bg, observed=20)
        assert stat.p_value == pytest.approx(float(hypergeom.sf(19, 1000, 100, 50)))
        assert 0.0 <= stat.p_value <= 1.0

    def test_co_occurrence_at_chance_is_not_enriched(self):
        bg = FakeBackground(1000, {SILDENAFIL.id: 100, PAH.id: 50}, {})
        stat = enrichment_for(candidate(), bg, observed=5)
        assert stat.ratio == pytest.approx(1.0)
        assert stat.p_value > 0.4

    def test_observed_comes_from_the_background_not_the_candidate(self):
        """The numerator must share a universe with the denominators."""
        bg = FakeBackground(
            500_000, {SILDENAFIL.id: 1420, PAH.id: 983}, {f"{SILDENAFIL.id}|{PAH.id}": 15}
        )
        stat = enrichment_for(candidate(evidence_ids=["one", "two"]), bg)
        assert stat.observed == 15                      # not 2
        assert stat.ratio > 5

    def test_counts_are_clamped_to_stay_coherent(self):
        """An entity cannot appear in fewer documents than the pair does."""
        bg = FakeBackground(100, {SILDENAFIL.id: 1, PAH.id: 1}, {})
        stat = enrichment_for(candidate(), bg, observed=10)
        assert stat.n_drug >= 10 and stat.n_disease >= 10
        assert stat.n_corpus >= stat.n_drug


class TestBenjaminiHochberg:
    def test_matches_hand_computed_example(self):
        p = [0.001, 0.008, 0.039, 0.041, 0.042]
        q = benjamini_hochberg(p)
        # q_i = min over j>=i of (p_j * m / j)
        assert q[0] == pytest.approx(0.005)
        assert q[1] == pytest.approx(0.02)
        assert q[4] == pytest.approx(0.042)

    def test_q_values_are_monotone_in_p(self):
        p = [0.2, 0.001, 0.05, 0.7, 0.01]
        q = benjamini_hochberg(p)
        pairs = sorted(zip(p, q))
        assert all(pairs[i][1] <= pairs[i + 1][1] + 1e-12 for i in range(len(pairs) - 1))

    def test_never_exceeds_one_and_handles_empty(self):
        assert benjamini_hochberg([]) == []
        assert all(v <= 1.0 for v in benjamini_hochberg([0.9, 0.95, 0.99]))

    def test_correction_is_stricter_than_raw_p(self):
        p = [0.04] * 100
        assert all(q > 0.04 - 1e-12 for q in benjamini_hochberg(p))


class TestDecay:
    def test_half_life_halves_the_weight(self):
        assert decay_weight(365, 365) == pytest.approx(0.5)
        assert decay_weight(730, 365) == pytest.approx(0.25)
        assert decay_weight(0, 365) == 1.0

    def test_future_dates_clamp_to_one(self):
        assert decay_weight(-100, 365) == 1.0

    def test_decayed_mass_sums_weights(self):
        now = datetime(2024, 1, 1, tzinfo=UTC)
        dates = [now, now - timedelta(days=365)]
        assert decayed_mass(dates, now, 365) == pytest.approx(1.5)

    def test_growth_ratio_is_add_one_smoothed(self):
        now = datetime(2024, 1, 1, tzinfo=UTC)
        recent = [now - timedelta(days=10)] * 3
        assert growth_ratio(recent, now, 365) == pytest.approx(4.0)   # (3+1)/(0+1)
        flat = recent + [now - timedelta(days=400)] * 3
        assert growth_ratio(flat, now, 365) == pytest.approx(1.0)     # (3+1)/(3+1)


class TestIndependence:
    def test_shared_authors_collapse_into_one_group(self):
        docs = [
            make_evidence(f"paper {i}", authors=["Smith J", "Jones A"],
                          institutions=["Same University"], source_id=f"S{i}")
            for i in range(5)
        ]
        result = effective_evidence_count(docs)
        assert result.n_author_groups == 1
        assert result.effective_n < len(docs)
        assert result.weight < 1.0

    def test_independent_groups_keep_full_weight(self):
        names = ["Okafor N", "Lindqvist P", "Baptista R", "Yamamoto K"]
        places = ["Kyoto University", "Lund Institute", "Lagos Hospital", "Sao Paulo College"]
        docs = [
            make_evidence(f"paper {i}", authors=[names[i]],
                          institutions=[places[i]], source_id=f"I{i}")
            for i in range(4)
        ]
        result = effective_evidence_count(docs)
        assert result.n_author_groups == 4
        assert result.weight == pytest.approx(1.0)

    def test_empty_input_is_safe(self):
        assert effective_evidence_count([]).weight == 1.0

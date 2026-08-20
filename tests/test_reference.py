"""The known-relationship reference layer.

These tests exist because the reference is now the component with the most
authority in the pipeline: it decides what is *not* a discovery. A silent bug
here either floods the output with settled science or erases a real signal, and
neither failure announces itself.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from bio_arb.models import Candidate, EntityKind, EntityRef
from bio_arb.noise.known import (
    KnownFilter,
    ReferenceIndications,
    TrialDerivedKnown,
    UndatedPolicy,
)
from bio_arb.normalize.lexicon import Lexicon
from bio_arb.storage.reference_db import IndicationRecord, IndicationReferenceStore

from .conftest import MYELOMA, PAH, SILDENAFIL, THALIDOMIDE

UTC = timezone.utc
NAPROXEN = EntityRef("RXCUI:7258", EntityKind.DRUG, "naproxen")
OSTEOARTHRITIS = EntityRef("MONDO:0005178", EntityKind.DISEASE, "osteoarthritis")
PULM_HTN = EntityRef("MONDO:0005149", EntityKind.DISEASE, "pulmonary hypertension")


def record(drug, disease, **over) -> IndicationRecord:
    base = dict(
        drug_id=drug.id,
        disease_id=disease.id,
        source="open_targets",
        relationship_type="approved_indication",
        source_drug_id="CHEMBL1",
        source_disease_id=disease.id,
        source_drug_name=drug.name,
        max_phase=4.0,
        known_since=None,
        source_version="OpenTargets_test",
    )
    base.update(over)
    return IndicationRecord(**base)


def pair(drug, disease) -> Candidate:
    return Candidate(drug=drug, disease=disease, evidence_ids=["e1", "e2"])


@pytest.fixture
def store(tmp_path) -> IndicationReferenceStore:
    return IndicationReferenceStore(sqlite_path=tmp_path / "ref.db")


# ---------------------------------------------------------------------------
# storage: schema, provenance, idempotency
# ---------------------------------------------------------------------------

class TestReferenceStore:
    def test_schema_is_created_and_lookup_is_indexed(self, store):
        cur = store.conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='index'")
        indexes = {r[0] for r in cur.fetchall()}
        assert "idx_indication_lookup" in indexes

    def test_round_trip_preserves_full_provenance(self, store):
        store.replace_source(
            "open_targets",
            [record(NAPROXEN, OSTEOARTHRITIS)],
            source_version="OpenTargets_25.06",
        )
        [row] = store.lookup(NAPROXEN.id, OSTEOARTHRITIS.id)
        assert row.source == "open_targets"
        assert row.source_drug_id == "CHEMBL1"
        assert row.source_disease_id == OSTEOARTHRITIS.id
        assert row.relationship_type == "approved_indication"
        assert row.max_phase == 4.0
        assert row.source_version == "OpenTargets_25.06"
        assert row.imported_at                      # stamped at import

    def test_unknown_pair_returns_nothing(self, store):
        store.replace_source("open_targets", [record(NAPROXEN, OSTEOARTHRITIS)], "v1")
        assert store.lookup(SILDENAFIL.id, MYELOMA.id) == []

    def test_duplicate_relationships_collapse(self, store):
        rows = [record(NAPROXEN, OSTEOARTHRITIS)] * 4
        written = store.replace_source("open_targets", rows, "v1")
        assert written == 1
        assert len(store.lookup(NAPROXEN.id, OSTEOARTHRITIS.id)) == 1
        assert "duplicate" in store.imports()[0]["detail"]

    def test_reimport_replaces_only_that_source(self, store):
        store.replace_source("open_targets", [record(NAPROXEN, OSTEOARTHRITIS)], "v1")
        store.replace_source(
            "curated",
            [record(SILDENAFIL, PAH, source="curated", known_since=2005)],
            "seed",
        )
        # re-importing open_targets must not disturb the curated overlay
        store.replace_source("open_targets", [record(SILDENAFIL, PULM_HTN)], "v2")
        assert store.lookup(NAPROXEN.id, OSTEOARTHRITIS.id) == []
        assert len(store.lookup(SILDENAFIL.id, PAH.id)) == 1
        assert store.stats()["per_source"]["curated"]["rows"] == 1

    def test_stats_separate_dated_from_undated(self, store):
        store.replace_source(
            "open_targets",
            [record(NAPROXEN, OSTEOARTHRITIS), record(SILDENAFIL, PULM_HTN)],
            "v1",
        )
        store.replace_source(
            "curated", [record(SILDENAFIL, PAH, source="curated", known_since=2005)], "seed"
        )
        stats = store.stats()
        assert stats["per_source"]["open_targets"]["dated"] == 0
        assert stats["per_source"]["curated"]["dated"] == 1
        assert stats["total_rows"] == 3


# ---------------------------------------------------------------------------
# the filter
# ---------------------------------------------------------------------------

class TestReferenceIndications:
    def _provider(self, records, policy=UndatedPolicy.SUPPRESS_ALL, lexicon=None):
        index: dict = {}
        for rec in records:
            index.setdefault((rec.drug_id, rec.disease_id), []).append(rec)
        return ReferenceIndications(index=index, lexicon=lexicon, undated_policy=policy)

    def test_known_relationship_is_suppressed(self):
        p = self._provider([record(NAPROXEN, OSTEOARTHRITIS)])
        verdict = p.check(pair(NAPROXEN, OSTEOARTHRITIS), None)
        assert verdict.known
        assert "open_targets" in verdict.detail
        assert "approved_indication" in verdict.detail

    def test_unknown_relationship_passes_through(self):
        p = self._provider([record(NAPROXEN, OSTEOARTHRITIS)])
        assert not p.check(pair(SILDENAFIL, PAH), None).known

    def test_missing_identifiers_never_match(self):
        """A candidate whose entity ids are absent from the reference is novel."""
        p = self._provider([record(NAPROXEN, OSTEOARTHRITIS)])
        ghost = EntityRef("RXCUI:000000", EntityKind.DRUG, "notadrug")
        assert not p.check(pair(ghost, OSTEOARTHRITIS), None).known

    def test_lookup_is_by_canonical_id_not_name(self):
        """Same name, different RxNorm id, must not match."""
        impostor = EntityRef("RXCUI:999999", EntityKind.DRUG, "naproxen")
        p = self._provider([record(NAPROXEN, OSTEOARTHRITIS)])
        assert not p.check(pair(impostor, OSTEOARTHRITIS), None).known

    def test_provenance_is_reported_in_the_verdict(self):
        p = self._provider(
            [record(NAPROXEN, OSTEOARTHRITIS, source_drug_id="CHEMBL154")]
        )
        detail = p.check(pair(NAPROXEN, OSTEOARTHRITIS), None).detail
        assert "CHEMBL154" in detail and OSTEOARTHRITIS.id in detail

    def test_strongest_assertion_wins(self):
        p = self._provider(
            [
                record(NAPROXEN, OSTEOARTHRITIS, relationship_type="reported_indication",
                       max_phase=0.0),
                record(NAPROXEN, OSTEOARTHRITIS, relationship_type="approved_indication",
                       max_phase=4.0),
            ]
        )
        assert "approved_indication" in p.check(pair(NAPROXEN, OSTEOARTHRITIS), None).detail


class TestUndatedPolicies:
    """The reference has no indication-level dates; the policy is explicit."""

    def _provider(self, policy):
        rows = [
            record(NAPROXEN, OSTEOARTHRITIS),                       # undated, approved
            record(SILDENAFIL, PULM_HTN, relationship_type="early_investigational_indication",
                   max_phase=1.0),                                  # undated, weak
            record(THALIDOMIDE, MYELOMA, source="curated",
                   relationship_type="curated_approval", known_since=2006),
        ]
        index: dict = {}
        for rec in rows:
            index.setdefault((rec.drug_id, rec.disease_id), []).append(rec)
        return ReferenceIndications(index=index, undated_policy=policy)

    def test_dated_rows_respect_the_cutoff(self):
        p = self._provider(UndatedPolicy.DATED_ONLY)
        assert not p.check(pair(THALIDOMIDE, MYELOMA), datetime(1998, 1, 1, tzinfo=UTC)).known
        assert p.check(pair(THALIDOMIDE, MYELOMA), datetime(2010, 1, 1, tzinfo=UTC)).known

    def test_dated_only_refuses_to_use_undated_rows(self):
        """The leak-free policy: no assertion without a date may suppress."""
        p = self._provider(UndatedPolicy.DATED_ONLY)
        assert not p.check(pair(NAPROXEN, OSTEOARTHRITIS), datetime(2002, 1, 1, tzinfo=UTC)).known

    def test_suppress_all_uses_undated_rows(self):
        p = self._provider(UndatedPolicy.SUPPRESS_ALL)
        assert p.check(pair(NAPROXEN, OSTEOARTHRITIS), datetime(2002, 1, 1, tzinfo=UTC)).known

    def test_approved_only_ignores_weak_assertions(self):
        p = self._provider(UndatedPolicy.APPROVED_ONLY)
        assert p.check(pair(NAPROXEN, OSTEOARTHRITIS), None).known
        assert not p.check(pair(SILDENAFIL, PULM_HTN), None).known

    def test_policy_does_not_change_itself_based_on_as_of(self):
        """Determinism: same provider, same pair, same verdict shape."""
        p = self._provider(UndatedPolicy.SUPPRESS_ALL)
        assert p.check(pair(NAPROXEN, OSTEOARTHRITIS), None).known
        assert p.check(pair(NAPROXEN, OSTEOARTHRITIS), datetime(1990, 1, 1, tzinfo=UTC)).known


class TestOntologyNeighbours:
    """Roll-up puts candidates on parent terms; the reference sits on children."""

    def test_child_approval_settles_the_parent_candidate(self, lexicon):
        lexicon.by_id[PAH.id] = PAH
        lexicon.by_id[PULM_HTN.id] = PULM_HTN
        lexicon.parents[PAH.id] = [PULM_HTN.id]
        lexicon._children = None

        index = {(SILDENAFIL.id, PAH.id): [record(SILDENAFIL, PAH)]}
        p = ReferenceIndications(
            index=index, lexicon=lexicon, undated_policy=UndatedPolicy.SUPPRESS_ALL
        )
        verdict = p.check(pair(SILDENAFIL, PULM_HTN), None)
        assert verdict.known
        assert "child" in verdict.detail

    def test_neighbour_matching_can_be_switched_off(self, lexicon):
        lexicon.by_id[PAH.id] = PAH
        lexicon.by_id[PULM_HTN.id] = PULM_HTN
        lexicon.parents[PAH.id] = [PULM_HTN.id]
        lexicon._children = None

        index = {(SILDENAFIL.id, PAH.id): [record(SILDENAFIL, PAH)]}
        p = ReferenceIndications(
            index=index, lexicon=lexicon, use_ontology_neighbours=False
        )
        assert not p.check(pair(SILDENAFIL, PULM_HTN), None).known


# ---------------------------------------------------------------------------
# normalisation coverage of the real imported reference
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def live():
    """The real imported store, when it exists; otherwise these tests skip."""
    try:
        store = IndicationReferenceStore()
        stats = store.stats()
    except Exception:
        pytest.skip("reference store unavailable")
    if stats["total_rows"] < 1000:
        pytest.skip("reference not imported; run scripts/build_indication_reference.py")
    index = store.load_all()
    store.close()
    return index, Lexicon.load(), stats


class TestImportedReferenceIsUsable:
    """Runs against the real store when it has been built; skips otherwise."""

    def test_reference_covers_the_established_competitors(self, live):
        """The pairs that outranked the target in the first backtest."""
        index, lexicon, _ = live
        provider = ReferenceIndications(
            index=index, lexicon=lexicon, undated_policy=UndatedPolicy.SUPPRESS_ALL
        )
        expected = [
            ("naproxen", "osteoarthritis"),
            ("atorvastatin", "myocardial infarction"),
            ("vardenafil", "erectile dysfunction"),
        ]
        for drug_name, disease_name in expected:
            d = lexicon.resolve(drug_name, EntityKind.DRUG, case_insensitive=True)
            s = lexicon.resolve(disease_name, EntityKind.DISEASE, case_insensitive=True)
            assert d and s, f"{drug_name}/{disease_name} did not resolve"
            assert provider.check(pair(d, s), None).known, f"{drug_name} -> {disease_name}"

    def test_drug_aliases_and_brand_names_resolve_to_one_id(self, live):
        _, lexicon, _ = live
        generic = lexicon.resolve("sildenafil", EntityKind.DRUG, case_insensitive=True)
        brand = lexicon.resolve("Viagra", EntityKind.DRUG, case_insensitive=True)
        assert generic and brand and generic.id == brand.id

    def test_disease_synonyms_resolve_to_one_id(self, live):
        _, lexicon, _ = live
        a = lexicon.resolve("multiple myeloma", EntityKind.DISEASE, case_insensitive=True)
        b = lexicon.resolve("plasma cell myeloma", EntityKind.DISEASE, case_insensitive=True)
        assert a and b and a.id == b.id

    def test_reference_is_large_and_multi_source(self, live):
        _, _, stats = live
        assert stats["total_rows"] > 10_000
        assert {"open_targets", "curated"} <= set(stats["per_source"])
        assert stats["distinct_drugs"] > 500


# ---------------------------------------------------------------------------
# filter-level metrics
# ---------------------------------------------------------------------------

class TestSuppressionMetrics:
    def test_metrics_attribute_suppression_to_a_source(self):
        index = {(NAPROXEN.id, OSTEOARTHRITIS.id): [record(NAPROXEN, OSTEOARTHRITIS)]}
        provider = ReferenceIndications(index=index)
        f = KnownFilter(providers=[provider])
        f.check(pair(NAPROXEN, OSTEOARTHRITIS), None)
        f.check(pair(SILDENAFIL, PAH), None)

        m = f.metrics()
        assert m["candidates_checked"] == 2
        assert m["suppressed_total"] == 1
        assert m["by_provider"]["reference"] == 1
        assert m["by_reference_source"]["reference:open_targets"] == 1
        assert "naproxen -> osteoarthritis" in m["examples"]["reference"]

    def test_backtests_still_exclude_providers_that_cannot_freeze(self):
        index = {(NAPROXEN.id, OSTEOARTHRITIS.id): [record(NAPROXEN, OSTEOARTHRITIS)]}
        f = KnownFilter(providers=[ReferenceIndications(index=index), TrialDerivedKnown([])])
        assert len(f.usable(datetime(2000, 1, 1, tzinfo=UTC))) == 2

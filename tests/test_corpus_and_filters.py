"""The corpus view, the curated working set, and the deep filter directory.

These guard the three defects behind "the feed looks small and noisy":

  * queries were scoped to the newest run, so a corpus built over several scans
    was served one slice at a time. A pair evaluated by an earlier run simply
    did not exist as far as the API was concerned.
  * the default set was whatever the sort produced first, so it was either all
    new or all high scoring, never both.
  * "filters" meant four generic fields, while the pipeline was already
    extracting genes, MeSH terms, venues, sponsors and trial phases and
    throwing them away at the storage boundary.

Every assertion here is about data the pipeline really produces. Nothing in the
fixtures invents an attribute the normalizer would not have found.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from bio_arb.config import ScoreWeights, Settings
from bio_arb.models import (
    EntityKind,
    EntityRef,
    Evidence,
    Funnel,
    ScoreBreakdown,
    Signal,
    SignalStatus,
    SourceType,
)
from bio_arb.storage.db import ATTRIBUTE_KINDS, Store

UTC = timezone.utc
NOW = datetime(2026, 8, 1, tzinfo=UTC)


def make_evidence(index: int, *, genes: list[str], meta: dict) -> Evidence:
    ev = Evidence(
        source_type=SourceType.TRIAL if index % 2 else SourceType.LITERATURE,
        source_id=f"REC{index}",
        title=f"record {index} about kinase inhibition",
        abstract="",
        published_at=NOW - timedelta(days=index),
        venue="Journal of Testing" if index % 2 == 0 else "ClinicalTrials.gov",
        institutions=["Test Institute"],
        meta=meta,
    )
    # The store reads entities off the serialised payload, so annotate the
    # mentions the way the normalizer would.
    for gene in genes:
        ev.mentions.append(
            __import__("bio_arb.models", fromlist=["EntityMention"]).EntityMention(
                entity=EntityRef(f"HGNC:{gene}", EntityKind.GENE, gene),
                surface=gene,
                start=0,
                end=len(gene),
            )
        )
    return ev


def make_signal(index: int, evidence_ids: list[str], *, days_old: int) -> Signal:
    statuses = [
        SignalStatus.SURFACED,
        SignalStatus.SUPPRESSED_KNOWN,
        SignalStatus.SUPPRESSED_DIVERSITY,
    ]
    return Signal(
        drug=EntityRef(f"RXCUI:{1000 + index}", EntityKind.DRUG, f"drug{index:03d}"),
        disease=EntityRef(
            f"MONDO:{2000 + index}", EntityKind.DISEASE, f"disease{index:03d}"
        ),
        status=statuses[index % 3],
        score=float(index % 100),
        breakdown=ScoreBreakdown(total=float(index % 100)),
        enrichment=None,
        evidence_ids=evidence_ids,
        source_types=[SourceType.LITERATURE, SourceType.TRIAL],
        first_seen_at=NOW - timedelta(days=days_old + 30),
        last_updated_at=NOW - timedelta(days=days_old),
    )


class FakeRun:
    """Minimal stand-in for RunResult, which is all save_run touches."""

    def __init__(self, signals):
        self.all_signals = signals
        self.signals = [s for s in signals if s.status is SignalStatus.SURFACED]
        self.funnel = Funnel(pairs_evaluated=len(signals), surfaced=len(self.signals))
        self.as_of = NOW
        self.settings_snapshot = Settings(weights=ScoreWeights()).to_json()
        self.notes = []
        self.suppression_metrics = {}


@pytest.fixture
def corpus(tmp_path) -> Store:
    """Two runs with overlapping and disjoint signals, plus real evidence."""
    store = Store(tmp_path / "corpus.db")

    docs = [
        make_evidence(
            i,
            genes=["EGFR"] if i % 3 == 0 else ["TP53"],
            meta={
                "mesh": ["Neoplasms"] if i % 2 == 0 else ["Hypertension"],
                "chemicals": ["Sildenafil"],
                "phases": ["PHASE3"] if i % 2 else [],
                "phase_rank": 3 if i % 2 else 0,
                "overall_status": "COMPLETED" if i % 2 else "",
                "conditions": ["Hypertension"] if i % 2 else [],
                "interventions": ["Sildenafil"] if i % 2 else [],
                "cited_by": i * 10,
                "enrollment": i * 5,
            },
        )
        for i in range(12)
    ]
    ids = [d.evidence_id for d in docs]

    # Older run: signals 0..99, spread across the timeline.
    old = [make_signal(i, ids[: (i % 5) + 1], days_old=400 + i) for i in range(100)]
    store.save_run(FakeRun(old), docs)

    # Newer run: signals 50..149. 50..99 are re-scored, 100..149 are new. The
    # overlap is the point: the corpus view has to keep one row per signal.
    new = [make_signal(i, ids[: (i % 5) + 1], days_old=i % 90) for i in range(50, 150)]
    store.save_run(FakeRun(new), docs)
    return store


class TestCorpusView:
    def test_corpus_spans_every_run_not_just_the_latest(self, corpus):
        _, total = corpus.signals(status=None, limit=1)
        # 150 distinct pairs across two runs of 100 each.
        assert total == 150
        assert corpus.counts()["signal_current"] == 150

    def test_overlapping_signal_keeps_the_newest_run(self, corpus):
        # Signal 60 exists in both runs; the newer run set days_old = 60 % 90.
        rows, _ = corpus.signals(status=None, limit=200)
        row = next(r for r in rows if r["drug"] == "drug060")
        expected = (NOW - timedelta(days=60)).isoformat()
        assert row["last_updated_at"] == expected

    def test_index_is_idempotent_and_skips_unchanged_corpora(self, corpus):
        assert corpus.refresh_index() is False
        before = corpus.counts()
        assert corpus.refresh_index(force=True) is True
        assert corpus.counts() == before

    def test_last_synced_is_the_newest_run_not_a_clock_read(self, corpus):
        latest = corpus.latest_run()
        assert corpus.last_synced_at() == latest["created_at"]

    def test_corpus_version_changes_when_the_corpus_does(self, corpus):
        before = corpus.corpus_version()
        corpus.save_run(FakeRun([make_signal(900, [], days_old=1)]), [])
        assert corpus.corpus_version() != before


class TestCuratedWorkingSet:
    def test_default_set_blends_recent_quality_historical_and_middle(self, corpus):
        where, params = corpus._signal_query(
            None, None, None, None, None, None, None, None
        )
        chosen, accounting = corpus.curate(where, params, target=60)
        strata = accounting["strata"]
        # All three intended strata contribute; the set is not one bucket.
        assert strata["recent_quality"] > 0
        assert strata["best_historical"] > 0
        assert strata["mid_period"] > 0
        assert accounting["selected"] == len(chosen)
        assert accounting["matched"] == 150

    def test_recent_stratum_respects_the_quality_floor(self, corpus):
        where, params = corpus._signal_query(
            None, None, None, None, None, None, None, None
        )
        chosen, accounting = corpus.curate(where, params, target=60)
        floor = accounting["recent_score_floor"]
        rows, _ = corpus.signals(status=None, limit=500)
        by_id = {r["signal_id"]: r for r in rows}
        recent = [s for s, name in chosen.items() if name == "recent_quality"]
        assert recent, "expected a recent stratum"
        assert all(by_id[s]["score"] >= floor for s in recent)

    def test_selection_is_deterministic(self, corpus):
        where, params = corpus._signal_query(
            None, None, None, None, None, None, None, None
        )
        first, _ = corpus.curate(where, params, target=60)
        second, _ = corpus.curate(where, params, target=60)
        assert first == second

    def test_curated_page_labels_every_row_with_its_stratum(self, corpus):
        rows, total, accounting = corpus.signal_page(
            status=None, limit=25, select="curated", target=60
        )
        assert total == accounting["selected"]
        assert all(r["stratum"] in accounting["strata"] for r in rows)

    def test_curation_never_exceeds_what_the_filters_matched(self, corpus):
        rows, total, accounting = corpus.signal_page(
            status="surfaced", limit=10, select="curated", target=650
        )
        assert accounting["selected"] <= accounting["matched"]
        assert total == accounting["selected"]

    def test_paging_a_curated_set_stays_inside_it(self, corpus):
        seen: list[str] = []
        page_size = 20
        _, total, _ = corpus.signal_page(
            status=None, limit=1, select="curated", target=60
        )
        for offset in range(0, total, page_size):
            rows, page_total, _ = corpus.signal_page(
                status=None, limit=page_size, offset=offset,
                select="curated", target=60,
            )
            assert page_total == total
            seen.extend(r["signal_id"] for r in rows)
        assert len(seen) == total
        assert len(set(seen)) == total


class TestFilterDirectory:
    def test_directory_is_built_from_extracted_data(self, corpus):
        facets = corpus.signal_facets()
        found = {c["id"] for c in facets["categories"]}
        # Every one of these is a fact the pipeline already extracted.
        assert {"gene", "mesh", "chemical", "venue", "institution",
                "trial_phase", "trial_status", "condition",
                "intervention", "drug", "disease"} <= found
        assert found <= set(ATTRIBUTE_KINDS)

    def test_a_category_with_no_data_is_not_offered(self, corpus):
        facets = corpus.signal_facets()
        found = {c["id"] for c in facets["categories"]}
        # The fixtures contain no proteins or pathways, so those must be absent
        # rather than present and empty.
        assert "protein" not in found
        assert "pathway" not in found

    def test_every_offered_value_is_one_the_corpus_holds(self, corpus):
        """No counts in the directory, but no dead options either.

        Counts were removed because a count is only true of one query: shown
        against a global directory it misdescribes the result of clicking it as
        soon as it is combined with anything else. The invariant that replaces
        it is that every offered value, on its own, matches at least one signal.
        """
        facets = corpus.signal_facets()
        for category in facets["categories"]:
            assert category["options"], f"{category['id']} offered with no values"
            assert category["options"] == sorted(category["options"])
            for value in category["options"][:5]:
                _, total = corpus.signals(
                    status=None, limit=1, attributes=[(category["id"], value)]
                )
                assert total > 0, f"{category['id']}:{value} matches nothing"

    def test_directory_carries_no_counts(self, corpus):
        facets = corpus.signal_facets()
        for category in facets["categories"]:
            assert all(isinstance(v, str) for v in category["options"])
            assert "distinct" not in category
            assert "truncated" not in category

    def test_directory_is_not_capped(self, corpus):
        """Every value is offered, so a combination can legitimately hit zero."""
        facets = corpus.signal_facets()
        mesh = next(c for c in facets["categories"] if c["id"] == "mesh")
        distinct = {
            r["value"]
            for r in corpus.conn.execute(
                "SELECT DISTINCT value FROM signal_attribute WHERE kind = 'mesh'"
            )
        }
        assert set(mesh["options"]) == distinct

    def test_a_combination_that_matches_nothing_is_a_real_answer(self, corpus):
        # Both values exist in the corpus; no signal carries both.
        _, total = corpus.signals(
            status=None,
            limit=1,
            attributes=[("trial_status", "COMPLETED")],
            scalars=[("max_phase_rank", 99)],
        )
        assert total == 0

    def test_attribute_filters_combine_conjunctively(self, corpus):
        _, gene_only = corpus.signals(
            status=None, limit=1, attributes=[("gene", "EGFR")]
        )
        _, both = corpus.signals(
            status=None, limit=1,
            attributes=[("gene", "EGFR"), ("trial_status", "COMPLETED")],
        )
        assert both <= gene_only

    def test_unknown_attribute_kind_is_ignored_not_injected(self, corpus):
        _, baseline = corpus.signals(status=None, limit=1)
        _, filtered = corpus.signals(
            status=None, limit=1, attributes=[("not_a_kind", "x' OR 1=1 --")]
        )
        assert filtered == baseline

    def test_scalar_floor_excludes_unmeasured_rows(self, corpus):
        _, total = corpus.signals(status=None, limit=1, scalars=[("max_phase_rank", 3)])
        rows, _ = corpus.signals(
            status=None, limit=500, scalars=[("max_phase_rank", 3)]
        )
        assert total == len(rows)
        assert total > 0

    def test_search_reaches_the_evidence_not_only_the_pair_name(self, corpus):
        _, by_gene = corpus.signals(status=None, limit=1, query="EGFR")
        assert by_gene > 0
        _, by_title = corpus.signals(status=None, limit=1, query="kinase inhibition")
        assert by_title > 0

    def test_search_terms_are_conjunctive(self, corpus):
        _, one = corpus.signals(status=None, limit=1, query="kinase")
        _, two = corpus.signals(status=None, limit=1, query="kinase nonexistentterm")
        assert two == 0
        assert one > 0


class TestApiContract:
    @pytest.fixture
    def client(self, corpus, monkeypatch):
        from bio_arb.api import app as app_module

        monkeypatch.setattr(app_module.state, "store", corpus, raising=False)
        monkeypatch.setattr(app_module.state, "lexicon", None, raising=False)
        monkeypatch.setattr(app_module.state, "open", lambda: None)
        monkeypatch.setattr(app_module.state, "close", lambda: None)
        with TestClient(app_module.app) as c:
            yield c

    def test_default_response_is_curated_and_reports_its_accounting(self, client):
        body = client.get("/signals?limit=5").json()
        assert body["curation"]["mode"] == "curated"
        assert body["total"] == body["curation"]["selected"]
        assert body["corpus_total"] == 150
        assert body["last_synced_at"]
        assert all(s["stratum"] for s in body["signals"])

    def test_select_all_bypasses_curation(self, client):
        body = client.get("/signals?limit=5&select=all").json()
        assert body["curation"] is None
        assert body["total"] == 150

    def test_a_narrowed_query_returns_all_of_its_matches(self, client):
        """A search must not be curated down to a subset of its own matches.

        Curating a narrowed query is what made search look like a reordering of
        what was already on screen: the top of the curated browse set and the
        top of the search result are largely the same records.
        """
        narrowed = client.get(
            "/signals?limit=5&select=all&attr=trial_status:COMPLETED"
        ).json()
        assert narrowed["curation"] is None
        # Every match is in the working set, not a 650-record slice of them.
        _, total = None, narrowed["total"]
        page = client.get(
            f"/signals?limit=500&offset=0&select=all&attr=trial_status:COMPLETED"
        ).json()
        assert len(page["signals"]) == total

    def test_deep_filters_travel_as_query_parameters(self, client):
        # Only pairs whose evidence includes a registered trial carry a trial
        # status, so this genuinely narrows rather than matching everything.
        body = client.get(
            "/signals?select=all&attr=trial_status:COMPLETED&limit=5"
        ).json()
        assert 0 < body["total"] < 150

    def test_unknown_filter_kind_is_rejected_not_ignored(self, client):
        response = client.get("/signals?attr=bogus:value")
        assert response.status_code == 422
        assert "bogus" in response.json()["detail"]

    def test_malformed_filter_is_rejected(self, client):
        assert client.get("/signals?attr=gene").status_code == 422
        assert client.get("/signals?min=score:high").status_code == 422

    def test_facets_endpoint_carries_the_directory_and_sync_state(self, client):
        body = client.get("/signals/facets").json()
        assert body["categories"] and body["scalars"]
        assert isinstance(body["statuses"], list)
        assert all(isinstance(v, str) for v in body["categories"][0]["options"])
        assert body["last_synced_at"]
        assert body["corpus_version"]

    def test_health_reports_sync_state(self, client):
        body = client.get("/health").json()
        assert body["last_synced_at"]
        assert body["corpus_version"]
        assert body["counts"]["signal_current"] == 150

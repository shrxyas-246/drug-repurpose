"""Search, filters, time range and pagination over stored signals.

These guard the fix for two reported defects:

  * "only ~50 results exist" - the storage layer always accepted limit/offset,
    but the API returned no total, so a client could not tell that more pages
    existed. The regression to prevent is `total` drifting away from the rows
    the same filters return.
  * filters that only apply to the page you are looking at. Every test here
    asserts the filter is applied *before* pagination, because a filter applied
    after slicing gives different answers on different pages.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from bio_arb.config import ScoreWeights, Settings
from bio_arb.events import EventBus
from bio_arb.models import (
    EntityKind,
    EntityRef,
    ScoreBreakdown,
    Signal,
    SignalStatus,
    SourceType,
)
from bio_arb.storage.db import Store

UTC = timezone.utc
NOW = datetime(2026, 8, 1, tzinfo=UTC)


def make_signal(index: int) -> Signal:
    """Deterministic spread across score, status, source mix and date."""
    statuses = [
        SignalStatus.SURFACED,
        SignalStatus.SUPPRESSED_KNOWN,
        SignalStatus.SUPPRESSED_DIVERSITY,
    ]
    sources = [
        [SourceType.LITERATURE, SourceType.TRIAL],
        [SourceType.LITERATURE],
        [SourceType.PREPRINT, SourceType.PATENT],
    ]
    drug = EntityRef(f"RXCUI:{1000 + index}", EntityKind.DRUG, f"drug{index:03d}")
    disease = EntityRef(
        f"MONDO:{2000 + index}", EntityKind.DISEASE,
        "myeloma" if index % 5 == 0 else f"disease{index:03d}",
    )
    return Signal(
        drug=drug,
        disease=disease,
        status=statuses[index % 3],
        score=float(index % 100),
        breakdown=ScoreBreakdown(total=float(index % 100)),
        enrichment=None,
        evidence_ids=[f"ev-{index}"],
        source_types=sources[index % 3],
        first_seen_at=NOW - timedelta(days=index),
        last_updated_at=NOW - timedelta(days=index),
    )


class FakeRun:
    """Minimal stand-in for RunResult, which is all save_run touches."""

    def __init__(self, signals):
        from bio_arb.models import Funnel

        self.all_signals = signals
        self.signals = [s for s in signals if s.status is SignalStatus.SURFACED]
        self.funnel = Funnel(pairs_evaluated=len(signals), surfaced=len(self.signals))
        self.as_of = NOW
        self.settings_snapshot = Settings(weights=ScoreWeights()).to_json()
        self.notes = []
        self.suppression_metrics = {}


@pytest.fixture
def store(tmp_path) -> Store:
    s = Store(tmp_path / "page.db")
    s.save_run(FakeRun([make_signal(i) for i in range(180)]), [])
    return s


class TestPagination:
    def test_total_counts_everything_not_just_the_page(self, store):
        rows, total = store.signals(status=None, limit=50, offset=0)
        assert len(rows) == 50
        assert total == 180

    def test_pages_do_not_overlap_and_cover_the_set(self, store):
        seen: list[str] = []
        for offset in (0, 50, 100, 150):
            rows, total = store.signals(status=None, limit=50, offset=offset)
            assert total == 180
            seen.extend(r["signal_id"] for r in rows)
        assert len(seen) == 180
        assert len(set(seen)) == 180          # no duplicates across pages

    def test_offset_past_the_end_is_empty_not_an_error(self, store):
        rows, total = store.signals(status=None, limit=50, offset=500)
        assert rows == [] and total == 180

    def test_ordering_is_stable_across_pages(self, store):
        first, _ = store.signals(status=None, limit=20, offset=0)
        second, _ = store.signals(status=None, limit=20, offset=20)
        scores = [r["score"] for r in first + second]
        assert scores == sorted(scores, reverse=True)

    def test_sort_options_change_the_order(self, store):
        recent, _ = store.signals(status=None, limit=5, sort="recent")
        oldest, _ = store.signals(status=None, limit=5, sort="oldest")
        assert recent[0]["last_updated_at"] > oldest[0]["last_updated_at"]

    def test_unknown_sort_falls_back_rather_than_injecting(self, store):
        rows, _ = store.signals(status=None, limit=5, sort="; DROP TABLE signals")
        assert len(rows) == 5           # fell back to the default ordering


class TestFilters:
    def test_status_filter_narrows_total(self, store):
        _, all_total = store.signals(status=None, limit=1)
        _, surfaced_total = store.signals(status="surfaced", limit=1)
        assert 0 < surfaced_total < all_total

    def test_search_matches_drug_or_disease(self, store):
        rows, total = store.signals(status=None, limit=100, query="myeloma")
        assert total == 36                       # every fifth signal
        assert all("myeloma" in r["disease"].lower() for r in rows)

    def test_search_is_applied_before_pagination(self, store):
        """The classic bug: filtering only what the page happened to contain."""
        page1, total = store.signals(status=None, limit=10, offset=0, query="myeloma")
        page2, total2 = store.signals(status=None, limit=10, offset=10, query="myeloma")
        assert total == total2 == 36
        assert all("myeloma" in r["disease"].lower() for r in page1 + page2)
        assert not {r["signal_id"] for r in page1} & {r["signal_id"] for r in page2}

    def test_source_type_filter_requires_every_requested_type(self, store):
        rows, total = store.signals(
            status=None, limit=100, source_types=["literature", "trial"]
        )
        assert total > 0
        for row in rows:
            assert "literature" in row["source_types"]
            assert "trial" in row["source_types"]

    def test_score_range_filter(self, store):
        rows, total = store.signals(status=None, limit=100, min_score=90)
        assert total > 0
        assert all(r["score"] >= 90 for r in rows)

    def test_time_range_filter_does_not_silently_drop_recent_data(self, store):
        """The time range must include the most recent signal at its top end."""
        newest, _ = store.signals(status=None, limit=1, sort="recent")
        cutoff = newest[0]["last_updated_at"][:10]
        rows, total = store.signals(status=None, limit=100, since=cutoff)
        assert total >= 1
        assert any(r["signal_id"] == newest[0]["signal_id"] for r in rows)

    def test_filters_combine(self, store):
        rows, total = store.signals(
            status=None, limit=100, query="myeloma", source_types=["literature"]
        )
        for row in rows:
            assert "myeloma" in row["disease"].lower()
            assert "literature" in row["source_types"]
        assert total <= 36


class TestFacets:
    def test_facets_describe_the_actual_run(self, store):
        facets = store.signal_facets()
        assert facets["total"] == 180
        assert set(facets["statuses"]) <= {
            "surfaced", "suppressed_known", "suppressed_diversity",
            "suppressed_enrichment", "suppressed_score", "candidate",
        }
        assert "literature" in facets["source_types"]
        assert facets["score_max"] >= facets["score_min"]

    def test_every_offered_status_returns_something(self, store):
        """The directory lists values, not counts - see storage/db.signal_facets.

        A count is only true of one query, so the directory stopped carrying
        them. What must still hold is that every status it offers is one the
        corpus really contains, so clicking it is never a dead option.
        """
        facets = store.signal_facets()
        assert facets["statuses"]
        for status in facets["statuses"]:
            _, total = store.signals(status=status, limit=1)
            assert total > 0, f"{status} is offered but matches nothing"


@pytest.fixture
def client(store, monkeypatch):
    from bio_arb.api import app as app_module

    monkeypatch.setattr(app_module.state, "open", lambda: None)
    monkeypatch.setattr(app_module.state, "close", lambda: None)
    app_module.state.store = store
    with TestClient(app_module.app) as c:
        yield c


class TestApiPagination:
    def test_response_carries_everything_a_pager_needs(self, client):
        body = client.get("/signals?status=all&limit=50&offset=0").json()
        assert body["total"] == 180
        assert body["count"] == 50
        assert body["limit"] == 50 and body["offset"] == 0
        assert body["has_more"] is True

    def test_last_page_reports_no_more(self, client):
        body = client.get("/signals?status=all&limit=50&offset=150").json()
        assert body["has_more"] is False
        assert body["count"] == 30

    def test_search_and_filter_via_query_params(self, client):
        body = client.get("/signals?status=all&q=myeloma&limit=5").json()
        assert body["total"] == 36
        body = client.get(
            "/signals?status=all&source_type=literature&source_type=trial&limit=5"
        ).json()
        assert body["total"] > 0

    def test_facets_endpoint_is_not_shadowed_by_signal_id_route(self, client):
        """/signals/facets must not be parsed as a signal id."""
        response = client.get("/signals/facets")
        assert response.status_code == 200
        assert "source_types" in response.json()

    def test_page_size_is_bounded(self, client):
        assert client.get("/signals?limit=5000").status_code == 422
        assert client.get("/signals?limit=0").status_code == 422

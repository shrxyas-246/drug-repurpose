"""Storage round-trip and the API contract the frontend depends on."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from bio_arb.config import ScoreWeights, Settings
from bio_arb.events import EventBus, EventType
from bio_arb.models import Feedback, SourceType
from bio_arb.noise.known import KnownFilter
from bio_arb.pipeline import Pipeline
from bio_arb.storage.db import Store

from .conftest import PAH, SILDENAFIL, FakeBackground, make_evidence

UTC = timezone.utc
NOW = datetime(2024, 1, 1, tzinfo=UTC)


@pytest.fixture
def run_and_store(tmp_path, normalizer):
    docs = [
        make_evidence(
            "sildenafil in pulmonary arterial hypertension",
            "Sildenafil improved haemodynamics in pulmonary arterial hypertension.",
            source_id="LIT1", source_type=SourceType.LITERATURE, days_ago=200, now=NOW,
        ),
        make_evidence(
            "Trial of sildenafil in pulmonary arterial hypertension",
            "Registered study.",
            source_id="NCT1", source_type=SourceType.TRIAL, days_ago=60, now=NOW,
            meta={"phase_rank": 3, "conditions": ["pulmonary arterial hypertension"],
                  "interventions": ["sildenafil"]},
        ),
    ]
    normalizer.annotate_all(docs)
    settings = Settings(weights=ScoreWeights())
    settings.surface_threshold = 10.0
    bg = FakeBackground(100_000, {SILDENAFIL.id: 500, PAH.id: 400},
                        {f"{SILDENAFIL.id}|{PAH.id}": 40})
    pipe = Pipeline(normalizer, KnownFilter(providers=[]), settings=settings, bus=EventBus())
    result = pipe.run(docs, as_of=NOW, background=bg, already_normalized=True)

    store = Store(tmp_path / "test.db")
    run_id = store.save_run(result, docs)
    return store, result, run_id


class TestStore:
    def test_run_and_signals_round_trip(self, run_and_store):
        store, result, run_id = run_and_store
        assert store.counts()["runs"] == 1
        assert store.counts()["evidence"] == 2
        latest = store.latest_run()
        assert latest["run_id"] == run_id
        assert latest["funnel"]["surfaced"] == result.funnel.surfaced

    def test_suppressed_signals_are_kept_for_audit(self, run_and_store):
        store, result, _ = run_and_store
        stored_all, total = store.signals(status=None, limit=500)
        assert len(stored_all) == len(result.all_signals)
        assert total == len(result.all_signals)

    def test_evidence_and_timeline_are_ordered_by_date(self, run_and_store):
        store, result, _ = run_and_store
        sig = result.signals[0]
        evidence = store.signal_evidence(sig.signal_id)
        assert len(evidence) >= 2
        dates = [e["published_at"] for e in evidence]
        assert dates == sorted(dates)
        timeline = store.timeline(sig.signal_id)
        assert [t["cumulative_evidence"] for t in timeline] == list(
            range(1, len(timeline) + 1)
        )

    def test_reingesting_the_same_evidence_does_not_duplicate(self, run_and_store):
        store, result, _ = run_and_store
        store.save_run(result, list(result.index.evidence_by_id.values()))
        assert store.counts()["evidence"] == 2      # deterministic ids dedupe

    def test_feedback_is_recorded(self, run_and_store):
        store, result, _ = run_and_store
        sig = result.signals[0]
        store.save_feedback(sig.signal_id, Feedback.CONFIRM, "looks plausible")
        store.save_feedback(sig.signal_id, Feedback.REJECT)
        assert store.feedback_summary() == {"confirm": 1, "reject": 1}
        assert len(store.feedback_for(sig.signal_id)) == 2


@pytest.fixture
def client(run_and_store, monkeypatch):
    from bio_arb.api import app as app_module

    store, result, _ = run_and_store
    monkeypatch.setattr(app_module.state, "open", lambda: None)
    monkeypatch.setattr(app_module.state, "close", lambda: None)
    app_module.state.store = store
    app_module.state.lexicon = object()
    with TestClient(app_module.app) as c:
        yield c, result


class TestApiContract:
    def test_health(self, client):
        c, _ = client
        body = c.get("/health").json()
        assert body["status"] == "ok"
        assert body["counts"]["signals"] > 0

    def test_signals_always_carry_the_funnel(self, client):
        """The denominator must not be separable from the results."""
        c, _ = client
        body = c.get("/signals").json()
        assert body["funnel"] is not None
        assert "pairs_evaluated" in body["funnel"]
        assert "not probabilities" in body["disclaimer"]

    def test_signal_detail_evidence_and_timeline(self, client):
        c, result = client
        sid = result.signals[0].signal_id
        detail = c.get(f"/signals/{sid}").json()
        assert detail["signal_id"] == sid
        assert detail["breakdown"]["notes"]
        assert len(c.get(f"/signals/{sid}/evidence").json()["evidence"]) >= 2
        assert len(c.get(f"/signals/{sid}/timeline").json()["timeline"]) >= 2

    def test_unknown_signal_is_404(self, client):
        c, _ = client
        assert c.get("/signals/does-not-exist").status_code == 404
        assert c.get("/signals/does-not-exist/evidence").status_code == 404

    def test_funnel_endpoint_explains_each_stage(self, client):
        c, _ = client
        body = c.get("/funnel").json()
        assert set(body["explanation"]) >= {
            "pairs_evaluated", "after_known_filter", "after_diversity_gate",
            "after_enrichment", "surfaced",
        }

    def test_feedback_endpoint(self, client):
        c, result = client
        sid = result.signals[0].signal_id
        r = c.post(f"/signals/{sid}/feedback", json={"action": "confirm"})
        assert r.status_code == 200
        assert r.json()["summary"]["confirm"] == 1

    def test_feedback_rejects_unknown_action(self, client):
        c, result = client
        sid = result.signals[0].signal_id
        assert c.post(f"/signals/{sid}/feedback", json={"action": "maybe"}).status_code == 422

    def test_injection_requires_a_corpus(self, client):
        c, _ = client
        r = c.post("/demo/inject", json={"title": "x"})
        assert r.status_code == 409

    def test_events_stream_replays_recent_history(self, client):
        from bio_arb.events import BUS

        c, _ = client
        BUS.emit(EventType.SIGNAL_UPDATED, signal_id="abc", score=42)
        with c.websocket_connect("/events") as ws:
            payload = ws.receive_json()
            assert "type" in payload and "at" in payload

"""HTTP + WebSocket API.

This is the transport layer and nothing else: no scoring, no filtering, no
science in the handlers. Every number it returns was produced by the pipeline
and persisted; the API's only jobs are to serve it and to stream events.

The contract is the one in the build brief, plus two additions the brief's own
rules imply:

  GET /funnel        the denominator. Present as a first-class endpoint so a
                     frontend cannot show signals without being able to show
                     what was rejected to produce them.
  POST /demo/inject  judge-triggered evidence injection that runs through the
                     *real* pipeline (see demo.py), not a frontend animation.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from ..config import SETTINGS
from ..events import BUS, EventType
from ..models import Feedback
from ..storage.db import Store
from .service import ServiceState

state = ServiceState()


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.open()
    yield
    state.close()


app = FastAPI(
    title="Biotech Arbitrage Engine",
    version="0.1.0",
    description=(
        "Cross-indication repurposing signal detection. Scores are triage "
        "signals, not probabilities and not medical advice."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # local prototype; tighten before any deployment
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------- read side --

@app.get("/health")
def health() -> dict[str, Any]:
    store: Store = state.store
    return {
        "status": "ok",
        "database": store.path,
        "counts": store.counts(),
        "latest_run": store.latest_run(),
        "lexicon_loaded": state.lexicon is not None,
        "events_emitted": BUS.counts,
    }


@app.get("/signals")
def list_signals(
    status: str | None = Query("surfaced", description="surfaced | suppressed_* | all"),
    limit: int = Query(50, ge=1, le=500, description="page size"),
    offset: int = Query(0, ge=0),
    q: str | None = Query(None, description="substring match on drug or disease"),
    source_type: list[str] | None = Query(
        None, description="repeatable; a signal must carry every one given"
    ),
    min_score: float | None = Query(None, ge=0, le=100),
    max_score: float | None = Query(None, ge=0, le=100),
    min_enrichment: float | None = Query(None, ge=0),
    since: str | None = Query(None, description="ISO date; filters last_updated_at"),
    until: str | None = Query(None, description="ISO date; filters last_updated_at"),
    sort: str = Query("score", description="score | score_asc | recent | oldest | first_seen"),
) -> dict[str, Any]:
    """One page of signals, with the total for the *same* filters.

    `total` is what makes pagination possible at all: without it the client
    cannot know whether another page exists, which is why the UI previously
    appeared to hold only the first 50 rows.
    """
    store: Store = state.store
    run = store.latest_run()
    signals, total = store.signals(
        status=None if status == "all" else status,
        limit=limit,
        offset=offset,
        query=q,
        source_types=source_type,
        min_score=min_score,
        max_score=max_score,
        min_enrichment=min_enrichment,
        since=since,
        until=until,
        sort=sort,
    )
    return {
        "run": run,
        # the denominator travels with the results, always
        "funnel": run["funnel"] if run else None,
        "count": len(signals),
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(signals) < total,
        "signals": signals,
        "disclaimer": (
            "Scores are triage signals for expert review, not probabilities "
            "and not medical advice."
        ),
    }


@app.get("/signals/facets")
def signal_facets() -> dict[str, Any]:
    """Filter options for the current run, derived from the stored data.

    Declared before /signals/{signal_id} so the literal path wins the match.
    The filter UI is built from this, so it cannot offer a filter the backend
    is unable to honour.
    """
    return state.store.signal_facets()


@app.get("/signals/{signal_id}")
def get_signal(signal_id: str) -> dict[str, Any]:
    signal = state.store.signal(signal_id)
    if signal is None:
        raise HTTPException(status_code=404, detail="signal not found")
    signal["feedback"] = state.store.feedback_for(signal_id)
    return signal


@app.get("/signals/{signal_id}/evidence")
def get_signal_evidence(signal_id: str) -> dict[str, Any]:
    if state.store.signal(signal_id) is None:
        raise HTTPException(status_code=404, detail="signal not found")
    return {"signal_id": signal_id, "evidence": state.store.signal_evidence(signal_id)}


@app.get("/signals/{signal_id}/timeline")
def get_signal_timeline(signal_id: str) -> dict[str, Any]:
    if state.store.signal(signal_id) is None:
        raise HTTPException(status_code=404, detail="signal not found")
    return {"signal_id": signal_id, "timeline": state.store.timeline(signal_id)}


@app.get("/funnel")
def get_funnel() -> dict[str, Any]:
    run = state.store.latest_run()
    if run is None:
        raise HTTPException(status_code=404, detail="no run recorded yet")
    return {
        "run_id": run["run_id"],
        "as_of": run["as_of"],
        "funnel": run["funnel"],
        "notes": run["notes"],
        # Per-stage suppression accounting, including which reference source
        # suppressed how many pairs. Selectivity is a first-class output, not a
        # log line.
        "suppression_metrics": run.get("metrics", {}),
        "explanation": {
            "pairs_evaluated": "every drug-disease pair that co-occurred at least once",
            "after_known_filter": "pairs that are not already an established indication",
            "after_diversity_gate": f"pairs backed by >= {SETTINGS.min_source_types} distinct source types",
            "after_enrichment": "pairs co-occurring more than chance predicts (hypergeometric + BH)",
            "surfaced": f"pairs scoring >= {SETTINGS.surface_threshold}",
        },
    }


@app.get("/reference")
def reference_status() -> dict[str, Any]:
    """What the known-relationship filter is actually consulting."""
    from ..storage.reference_db import IndicationReferenceStore

    store = IndicationReferenceStore()
    try:
        return {"stats": store.stats(), "imports": store.imports()}
    finally:
        store.close()


# --------------------------------------------------------------- write side --

@app.post("/signals/{signal_id}/feedback")
def submit_feedback(
    signal_id: str,
    action: str = Body(..., embed=True),
    note: str = Body("", embed=True),
) -> dict[str, Any]:
    if state.store.signal(signal_id) is None:
        raise HTTPException(status_code=404, detail="signal not found")
    try:
        parsed = Feedback(action.lower())
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=f"action must be one of {[f.value for f in Feedback]}",
        )
    feedback_id = state.store.save_feedback(signal_id, parsed, note)
    BUS.emit(
        EventType.FEEDBACK_SUBMITTED,
        signal_id=signal_id,
        action=parsed.value,
        feedback_id=feedback_id,
    )
    return {
        "feedback_id": feedback_id,
        "signal_id": signal_id,
        "action": parsed.value,
        "summary": state.store.feedback_summary(),
    }


@app.post("/scan")
def trigger_scan(
    drugs: list[str] = Body(..., embed=True),
    limit: int = Body(150, embed=True),
    focus_pairs: int = Body(20, embed=True),
) -> dict[str, Any]:
    """Run the detector over live evidence for a watchlist and persist it."""
    if not drugs:
        raise HTTPException(status_code=422, detail="at least one drug is required")
    result = state.run_scan(drugs, limit=limit, focus_pairs=focus_pairs)
    return {
        "run_id": result["run_id"],
        "funnel": result["funnel"],
        "surfaced": result["surfaced"],
        "notes": result["notes"],
    }


@app.post("/demo/inject")
def demo_inject(
    title: str = Body(..., embed=True),
    abstract: str = Body("", embed=True),
    source_type: str = Body("demo", embed=True),
    source_id: str = Body("", embed=True),
) -> dict[str, Any]:
    """Inject one evidence record through the real pipeline.

    The injected record is flagged as demo evidence and cannot on its own make a
    pair eligible: the diversity gate ignores demo sources. What it *can* do is
    move a pair that real evidence already supports, which is the honest version
    of the demo.
    """
    if not state.has_corpus():
        raise HTTPException(
            status_code=409,
            detail="run POST /scan first - injection updates a live corpus",
        )
    return state.inject(title=title, abstract=abstract, source_type=source_type,
                        source_id=source_id)


# ---------------------------------------------------------------- streaming --

@app.websocket("/events")
async def events(ws: WebSocket) -> None:
    await ws.accept()
    queue = BUS.subscribe()
    try:
        for event in BUS.history[-25:]:
            await ws.send_text(event.encode())
        while True:
            event = await queue.get()
            await ws.send_text(event.encode())
    except WebSocketDisconnect:
        pass
    except asyncio.CancelledError:
        raise
    finally:
        BUS.unsubscribe(queue)

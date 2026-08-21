"""HTTP + WebSocket API.

This is the transport layer and nothing else: no scoring, no filtering, no
science in the handlers. Every number it returns was produced by the pipeline
and persisted; the API's only jobs are to serve it and to stream events.

The contract is the one in the build brief, plus three additions the brief's own
rules imply:

  GET /funnel        the denominator. Present as a first-class endpoint so a
                     frontend cannot show signals without being able to show
                     what was rejected to produce them.
  GET /signals/facets the filter directory, derived from stored data, so the UI
                     cannot offer a filter the backend has no way to honour.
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
from ..storage.db import ATTRIBUTE_KINDS, SCALAR_FILTERS, Store
from .service import ServiceState

state = ServiceState()

#: How often the corpus watcher looks for a change written by someone else.
CORPUS_POLL_SECONDS = 3.0


async def _watch_corpus() -> None:
    """Turn out-of-band database changes into events on the existing bus.

    Runs inside the API process because that is where the store handle lives.
    A scan started from the CLI, a restored database, or any other writer
    changes `corpus_version`; without this the socket would stay silent and the
    frontend would keep serving a dataset that no longer exists.
    """
    store: Store = state.store
    version = store.corpus_version()
    while True:
        await asyncio.sleep(CORPUS_POLL_SECONDS)
        try:
            changed = await asyncio.to_thread(store.refresh_index)
            current = store.corpus_version()
        except Exception:
            # A transient read failure is not a corpus change, and must never
            # be reported as one.
            continue
        if current and current != version:
            version = current
            BUS.emit(
                EventType.CORPUS_CHANGED,
                corpus_version=current,
                last_synced_at=store.last_synced_at(),
                signals=store.counts().get("signal_current", 0),
                rebuilt=changed,
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.open()
    watcher = asyncio.create_task(_watch_corpus())
    try:
        yield
    finally:
        watcher.cancel()
        try:
            await watcher
        except asyncio.CancelledError:
            pass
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


def _parse_pairs(
    raw: list[str] | None, allowed: dict[str, Any], name: str
) -> list[tuple[str, Any]]:
    """Parse repeatable `kind:value` parameters against a whitelist.

    Unknown kinds are rejected rather than ignored: silently dropping a filter
    returns a result set that does not match what the user asked for, which is
    exactly the failure mode this endpoint exists to avoid.
    """
    out: list[tuple[str, Any]] = []
    for item in raw or ():
        kind, sep, value = item.partition(":")
        if not sep or not value:
            raise HTTPException(
                status_code=422, detail=f"{name} must be '<kind>:<value>', got {item!r}"
            )
        if kind not in allowed:
            raise HTTPException(
                status_code=422,
                detail=f"unknown {name} kind {kind!r}; allowed: {sorted(allowed)}",
            )
        out.append((kind, value))
    return out


# ---------------------------------------------------------------- read side --

@app.get("/health")
def health() -> dict[str, Any]:
    store: Store = state.store
    return {
        "status": "ok",
        "database": store.path,
        "counts": store.counts(),
        "latest_run": store.latest_run(),
        "last_synced_at": store.last_synced_at(),
        "corpus_version": store.corpus_version(),
        "lexicon_loaded": state.lexicon is not None,
        "events_emitted": BUS.counts,
    }


@app.get("/signals")
def list_signals(
    status: str | None = Query("all", description="surfaced | suppressed_* | all"),
    limit: int = Query(50, ge=1, le=500, description="page size"),
    offset: int = Query(0, ge=0),
    q: str | None = Query(None, description="full-text over the pair, its entities and its evidence"),
    source_type: list[str] | None = Query(
        None, description="repeatable; a signal must carry every one given"
    ),
    attr: list[str] | None = Query(
        None,
        description="repeatable domain filter, '<kind>:<value>' - see /signals/facets",
    ),
    min: list[str] | None = Query(
        None, description="repeatable numeric floor, '<field>:<value>'"
    ),
    min_score: float | None = Query(None, ge=0, le=100),
    max_score: float | None = Query(None, ge=0, le=100),
    min_enrichment: float | None = Query(None, ge=0),
    since: str | None = Query(None, description="ISO date; filters last_updated_at"),
    until: str | None = Query(None, description="ISO date; filters last_updated_at"),
    sort: str = Query("score", description="score | score_asc | recent | oldest | first_seen | evidence | enrichment"),
    select: str = Query(
        "auto",
        description=(
            "auto (curated while nothing narrows the query, all once something"
            " does) | curated | all"
        ),
    ),
    target: int = Query(650, ge=50, le=2000, description="curated working-set size"),
) -> dict[str, Any]:
    """One page of the working set, with the total for the *same* filters.

    Three things make this more than "the first N rows":

      * it reads the corpus view, not one run. A scan only touches the pairs its
        watchlist reaches, so scoping the feed to the newest run showed a few
        hundred rows out of thousands.
      * `select=curated` assembles the working set from three strata - recent
        signals above a quality floor, the strongest signals of any age, and the
        middle of the timeline - and reports the accounting for that choice.
      * `select=auto`, the default, applies that curation *only while nothing
        narrows the query*. Curating a search or a filter is what makes it look
        like a reordering of what was already on screen: the top of the curated
        browse set and the top of a search are largely the same records, and a
        broad filter gets cut to the target size instead of returning what it
        matched. A narrowed query returns all of its matches, ranked.
    """
    store: Store = state.store
    attributes = _parse_pairs(attr, ATTRIBUTE_KINDS, "attr")
    scalar_pairs = _parse_pairs(min, SCALAR_FILTERS, "min")
    scalars: list[tuple[str, float]] = []
    for field, value in scalar_pairs:
        try:
            scalars.append((field, float(value)))
        except ValueError:
            raise HTTPException(
                status_code=422, detail=f"min {field!r} must be numeric, got {value!r}"
            )

    narrowed = any(
        (
            status not in (None, "all"),
            bool(q and q.strip()),
            bool(source_type),
            bool(attributes),
            bool(scalars),
            min_score is not None,
            max_score is not None,
            min_enrichment is not None,
            bool(since),
            bool(until),
        )
    )
    if select == "auto":
        select = "all" if narrowed else "curated"

    run = store.latest_run()
    signals, total, curation = store.signal_page(
        status=None if status in (None, "all") else status,
        limit=limit,
        offset=offset,
        query=q,
        source_types=source_type,
        attributes=attributes,
        scalars=scalars,
        min_score=min_score,
        max_score=max_score,
        min_enrichment=min_enrichment,
        since=since,
        until=until,
        sort=sort,
        select="curated" if select == "curated" else "all",
        target=target,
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
        "curation": curation,
        "corpus_total": store.counts().get("signal_current", 0),
        "last_synced_at": store.last_synced_at(),
        "corpus_version": store.corpus_version(),
        "disclaimer": (
            "Scores are triage signals for expert review, not probabilities "
            "and not medical advice."
        ),
    }


@app.get("/signals/facets")
def signal_facets() -> dict[str, Any]:
    """Filter options for the current corpus, derived from the stored data.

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

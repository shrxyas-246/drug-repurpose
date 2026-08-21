"""Event types and an in-process bus.

The brief puts Go in charge of events, concurrency and delivery. Go is not
installed in this environment, so the event layer is implemented in Python -
but deliberately as a *wire format first*: every event is a flat JSON object
with a `type` discriminator and no Python-specific structure, and the bus is a
narrow publish/subscribe interface. Swapping this for a Go service means
reimplementing `EventBus`, not touching the science.

Event types are exactly those named in the brief.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable


class EventType(str, Enum):
    EVIDENCE_INGESTED = "EVIDENCE_INGESTED"
    ENTITY_NORMALIZED = "ENTITY_NORMALIZED"
    CANDIDATE_CREATED = "CANDIDATE_CREATED"
    SIGNAL_UPDATED = "SIGNAL_UPDATED"
    SIGNAL_SURFACED = "SIGNAL_SURFACED"
    SIGNAL_SUPPRESSED = "SIGNAL_SUPPRESSED"
    FEEDBACK_SUBMITTED = "FEEDBACK_SUBMITTED"
    RUN_COMPLETED = "RUN_COMPLETED"
    # Emitted when the stored corpus changes underneath the API - including
    # by a writer in another process, which no pipeline event would cover.
    CORPUS_CHANGED = "CORPUS_CHANGED"


@dataclass
class Event:
    type: EventType
    payload: dict[str, Any] = field(default_factory=dict)
    at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_json(self) -> dict[str, Any]:
        return {"type": self.type.value, "at": self.at.isoformat(), **self.payload}

    def encode(self) -> str:
        return json.dumps(self.to_json())


class EventBus:
    """Fan-out to synchronous listeners and to async subscriber queues."""

    def __init__(self, history_limit: int = 500) -> None:
        self._listeners: list[Callable[[Event], None]] = []
        self._queues: list[asyncio.Queue] = []
        self.history: list[Event] = []
        self.history_limit = history_limit
        self.counts: dict[str, int] = {}

    def on(self, listener: Callable[[Event], None]) -> None:
        self._listeners.append(listener)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._queues.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._queues:
            self._queues.remove(q)

    def emit(self, type_: EventType, **payload: Any) -> Event:
        event = Event(type_, payload)
        self.counts[type_.value] = self.counts.get(type_.value, 0) + 1
        self.history.append(event)
        if len(self.history) > self.history_limit:
            del self.history[: len(self.history) - self.history_limit]
        for listener in self._listeners:
            try:
                listener(event)
            except Exception:      # a broken listener must not stop the pipeline
                pass
        for q in list(self._queues):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                # a slow websocket client drops events rather than stalling the run
                pass
        return event


BUS = EventBus()

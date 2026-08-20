"""Ingestion plumbing: cached, polite HTTP + the source adapter contract.

Rules enforced here:
  * every adapter declares whether it can honour an `as_of` cutoff; adapters that
    cannot are excluded from backtests (otherwise the backtest leaks the future);
  * responses are cached on disk so a backtest is reproducible and cheap to rerun;
  * adapters yield `Evidence` and nothing else - no scoring, no storage.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Protocol, runtime_checkable

import httpx

from ..config import CACHE, SETTINGS
from ..models import Evidence, SourceType


@dataclass
class TopicQuery:
    """What to go looking for.

    `terms` are OR-ed. A topic is usually one anchor entity (a drug, or a disease)
    plus its synonyms, because that is how a radar sweep works: watch an anchor,
    see what shows up next to it.
    """

    terms: list[str]
    label: str = ""

    def __post_init__(self) -> None:
        if not self.label:
            self.label = self.terms[0] if self.terms else "query"


class HttpCache:
    """Content-addressed on-disk cache. Keys include the full URL + params."""

    def __init__(self, root: Path | None = None, enabled: bool | None = None) -> None:
        self.root = Path(root or CACHE / "http")
        self.enabled = SETTINGS.http_cache_enabled if enabled is None else enabled
        self.root.mkdir(parents=True, exist_ok=True)
        self.hits = 0
        self.misses = 0

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode()).hexdigest()
        return self.root / digest[:2] / f"{digest}.json"

    def get(self, key: str) -> Any | None:
        if not self.enabled:
            return None
        p = self._path(key)
        if p.exists():
            self.hits += 1
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                p.unlink(missing_ok=True)
                return None
        self.misses += 1
        return None

    def put(self, key: str, value: Any) -> None:
        if not self.enabled:
            return
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value), encoding="utf-8")


class HttpClient:
    """Thin wrapper: retries, a small politeness delay, and caching."""

    def __init__(
        self,
        cache: HttpCache | None = None,
        min_interval: float = 0.34,
        set_user_agent: bool = True,
    ) -> None:
        self.cache = cache or HttpCache()
        self.min_interval = min_interval
        self.set_user_agent = set_user_agent
        self._last_call = 0.0
        self._lock = threading.Lock()
        headers = {"Accept": "application/json"}
        if set_user_agent:
            headers["User-Agent"] = SETTINGS.user_agent
        self._client = httpx.Client(
            timeout=SETTINGS.http_timeout,
            headers=headers,
            follow_redirects=True,
        )
        self.requests_made = 0

    def sibling(self, set_user_agent: bool) -> "HttpClient":
        """A second client sharing this cache but with different headers.

        ClinicalTrials.gov returns 403 for *any* custom User-Agent (verified
        against the live API: httpx's own default UA is accepted, a descriptive
        one is not), so that adapter needs a client that does not set one.
        """
        return HttpClient(
            cache=self.cache,
            min_interval=self.min_interval,
            set_user_agent=set_user_agent,
        )

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        key = url + "?" + json.dumps(params or {}, sort_keys=True)
        cached = self.cache.get(key)
        if cached is not None:
            return cached

        last_err: Exception | None = None
        for attempt in range(3):
            # httpx.Client is thread-safe; the pacing state is not, so the
            # throttle is taken under a lock while the request itself is not.
            with self._lock:
                delta = time.monotonic() - self._last_call
                if delta < self.min_interval:
                    time.sleep(self.min_interval - delta)
                self._last_call = time.monotonic()
            try:
                resp = self._client.get(url, params=params)
                self.requests_made += 1
                if resp.status_code == 429:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                resp.raise_for_status()
                data = resp.json()
                self.cache.put(key, data)
                return data
            except Exception as exc:  # noqa: BLE001 - retried, then surfaced
                last_err = exc
                time.sleep(1.0 * (attempt + 1))
        raise RuntimeError(f"GET failed after retries: {url} :: {last_err}")

    def close(self) -> None:
        self._client.close()


@runtime_checkable
class SourceAdapter(Protocol):
    """Contract every ingestion source implements."""

    name: str
    source_type: SourceType
    supports_as_of: bool

    def fetch(
        self,
        query: TopicQuery,
        as_of: datetime | None = None,
        limit: int = 200,
    ) -> Iterator[Evidence]:
        ...


@dataclass
class IngestReport:
    """What actually happened during a sweep - reported, never assumed."""

    per_source: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    requests_made: int = 0
    cache_hits: int = 0

    @property
    def total(self) -> int:
        return sum(self.per_source.values())


def parse_date(value: str | None) -> datetime | None:
    """Parse the handful of date shapes these APIs actually emit."""
    if not value:
        return None
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def within_cutoff(dt: datetime | None, as_of: datetime | None) -> bool:
    """Time-freeze guard. Undated records are dropped when a cutoff is active."""
    if as_of is None:
        return dt is not None
    if dt is None:
        return False
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    return dt <= as_of

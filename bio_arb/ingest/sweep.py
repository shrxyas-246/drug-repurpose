"""Ingestion orchestration: run adapters over topics, dedupe, report.

Deduplication is by `Evidence.evidence_id`, which is a deterministic hash of
(source_type, source_id). Re-running a sweep therefore converges rather than
inflating counts - which matters, because inflated counts would inflate every
enrichment statistic downstream.
"""
from __future__ import annotations

from datetime import datetime
from typing import Iterable, Sequence

from ..models import Evidence, SourceType
from .base import HttpClient, IngestReport, SourceAdapter, TopicQuery
from .biorxiv import BioRxivAdapter
from .clinicaltrials import ClinicalTrialsAdapter
from .europepmc import EuropePmcAdapter


def default_adapters(client: HttpClient, live: bool = True) -> list[SourceAdapter]:
    """Literature + preprints + trials.

    `live=False` (backtest mode) drops adapters that cannot honour a cutoff.
    """
    adapters: list[SourceAdapter] = [
        EuropePmcAdapter(client, SourceType.LITERATURE),
        EuropePmcAdapter(client, SourceType.PREPRINT),
        EuropePmcAdapter(client, SourceType.PATENT),
        ClinicalTrialsAdapter(client),
    ]
    if live:
        adapters.append(BioRxivAdapter(client))
    return [a for a in adapters if live or a.supports_as_of]


def sweep(
    adapters: Sequence[SourceAdapter],
    topics: Iterable[TopicQuery],
    as_of: datetime | None = None,
    limit_per_source: int = 200,
    client: HttpClient | None = None,
) -> tuple[list[Evidence], IngestReport]:
    report = IngestReport()
    by_id: dict[str, Evidence] = {}
    topics = list(topics)

    for adapter in adapters:
        if as_of is not None and not adapter.supports_as_of:
            report.errors.append(
                f"{adapter.name}: skipped, cannot honour as_of cutoff"
            )
            continue
        count = 0
        for topic in topics:
            try:
                for ev in adapter.fetch(topic, as_of=as_of, limit=limit_per_source):
                    if ev.evidence_id not in by_id:
                        by_id[ev.evidence_id] = ev
                        count += 1
            except Exception as exc:  # noqa: BLE001 - one bad source must not kill the sweep
                report.errors.append(f"{adapter.name}[{topic.label}]: {exc}")
        report.per_source[adapter.name] = count

    # Adapters may hold sibling clients (see HttpClient.sibling), so count them
    # all rather than only the one the caller passed in.
    clients = {id(c): c for c in ([client] if client else [])}
    for adapter in adapters:
        c = getattr(adapter, "client", None)
        if c is not None:
            clients.setdefault(id(c), c)
    report.requests_made = sum(c.requests_made for c in clients.values())
    caches = {id(c.cache): c.cache for c in clients.values()}   # siblings share a cache
    report.cache_hits = sum(cache.hits for cache in caches.values())

    evidence = sorted(by_id.values(), key=lambda e: e.published_at)
    return evidence, report

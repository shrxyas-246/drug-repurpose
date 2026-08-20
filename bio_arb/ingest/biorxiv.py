"""bioRxiv / medRxiv adapter.

Honest limitation: the bioRxiv API has no keyword search - only date-window
listing. So this adapter sweeps a recent window and filters locally by term.
That makes it excellent for *velocity* on live data and impractical as a
historical backtest source, which is why `supports_as_of` is False and the
backtest uses Europe PMC's PPR (preprint) channel for historical preprints
instead. See CLAUDE.md, "Time-freezing".
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

from ..models import Evidence, SourceType
from .base import HttpClient, TopicQuery, parse_date

BASE = "https://api.biorxiv.org/details"


class BioRxivAdapter:
    name = "biorxiv"
    source_type = SourceType.PREPRINT
    supports_as_of = False          # window sweep only; excluded from backtests

    def __init__(
        self,
        client: HttpClient,
        server: str = "biorxiv",
        window_days: int = 21,
        max_pages: int = 12,
    ) -> None:
        self.client = client
        self.server = server
        self.window_days = window_days
        self.max_pages = max_pages
        self.name = f"biorxiv:{server}"

    def fetch(
        self,
        query: TopicQuery,
        as_of: datetime | None = None,
        limit: int = 200,
    ) -> Iterator[Evidence]:
        end = as_of or datetime.now(timezone.utc)
        start = end - timedelta(days=self.window_days)
        patterns = [
            re.compile(rf"\b{re.escape(t.lower())}\b") for t in query.terms if t.strip()
        ]
        yielded = 0
        for page in range(self.max_pages):
            url = (
                f"{BASE}/{self.server}/"
                f"{start.strftime('%Y-%m-%d')}/{end.strftime('%Y-%m-%d')}/{page * 100}"
            )
            data = self.client.get_json(url, None)
            batch = data.get("collection", []) or []
            if not batch:
                return
            for rec in batch:
                blob = f"{rec.get('title', '')} {rec.get('abstract', '')}".lower()
                if patterns and not any(p.search(blob) for p in patterns):
                    continue
                ev = self._to_evidence(rec)
                if ev is None:
                    continue
                yielded += 1
                yield ev
                if yielded >= limit:
                    return

    def _to_evidence(self, rec: dict[str, Any]) -> Evidence | None:
        doi = rec.get("doi")
        published = parse_date(rec.get("date"))
        title = (rec.get("title") or "").strip()
        if not (doi and published and title):
            return None
        authors = [a.strip() for a in (rec.get("authors") or "").split(";") if a.strip()]
        inst = rec.get("author_corresponding_institution") or ""
        return Evidence(
            source_type=SourceType.PREPRINT,
            source_id=f"doi:{doi}",
            title=title,
            abstract=(rec.get("abstract") or "").strip(),
            published_at=published,
            url=f"https://doi.org/{doi}",
            venue=rec.get("server", self.server),
            authors=authors,
            institutions=[inst] if inst else [],
            meta={
                "doi": doi,
                "category": rec.get("category", ""),
                "version": rec.get("version", ""),
                "published_journal": rec.get("published", "NA"),
            },
        )

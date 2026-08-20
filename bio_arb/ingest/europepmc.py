"""Europe PMC adapter.

Europe PMC indexes peer-reviewed literature (MED/PMC/AGR), preprints (PPR,
covering bioRxiv/medRxiv) and patents (PAT). We expose it as one adapter per
source type so the evidence-diversity gate sees genuinely distinct kinds of
evidence rather than three flavours of the same feed.

Patents earn their place twice over. They run back decades, whereas preprint
servers did not exist before 2013 and trial registration was sparse before the
2007 FDAAA mandate - without them the hard two-source gate is close to
unsatisfiable for a 2003 cutoff. And a patent filed on a new indication is a
meaningful early repurposing signal in its own right.

Time-freezing uses the FIRST_PDATE range filter, which the API applies
server-side - verified against live responses.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Iterator

from ..models import Evidence, SourceType
from .base import HttpClient, TopicQuery, parse_date, within_cutoff

BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"

EPOCH_START = "1900-01-01"

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def clean_text(raw: str | None) -> str:
    """Europe PMC abstracts carry inline markup such as <h4>Aims</h4>."""
    if not raw:
        return ""
    return _WS.sub(" ", _TAG.sub(" ", raw)).strip()


def _quote(term: str) -> str:
    return term.replace('"', "").strip()


class EuropePmcAdapter:
    """One adapter instance per source type (literature or preprint)."""

    DEFAULT_VENUE = {"PPR": "preprint server", "PAT": "patent office"}

    SRC_CLAUSE = {
        SourceType.PREPRINT: "(SRC:PPR)",
        SourceType.PATENT: "(SRC:PAT)",
        SourceType.LITERATURE: "(NOT SRC:PPR AND NOT SRC:PAT)",
    }

    def __init__(
        self,
        client: HttpClient,
        source_type: SourceType = SourceType.LITERATURE,
        page_size: int = 100,
    ) -> None:
        if source_type not in (
            SourceType.LITERATURE, SourceType.PREPRINT, SourceType.PATENT
        ):
            raise ValueError(
                "EuropePmcAdapter serves literature, preprints or patents"
            )
        self.client = client
        self.source_type = source_type
        self.page_size = page_size
        self.name = f"europepmc:{source_type.value}"
        self.supports_as_of = True

    # -- query construction -------------------------------------------------

    def build_query(self, query: TopicQuery, as_of: datetime | None) -> str:
        terms = " OR ".join(f'TITLE_ABS:"{_quote(t)}"' for t in query.terms if t.strip())
        parts = [f"({terms})"]
        # SRC:PPR isolates preprints, SRC:PAT patents; excluding both isolates
        # indexed literature.
        parts.append(self.SRC_CLAUSE[self.source_type])
        end = (as_of or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        parts.append(f"(FIRST_PDATE:[{EPOCH_START} TO {end}])")
        return " AND ".join(parts)

    # -- fetch --------------------------------------------------------------

    def fetch(
        self,
        query: TopicQuery,
        as_of: datetime | None = None,
        limit: int = 200,
    ) -> Iterator[Evidence]:
        q = self.build_query(query, as_of)
        cursor = "*"
        seen = 0
        while seen < limit:
            page = min(self.page_size, limit - seen)
            data = self.client.get_json(
                BASE,
                {
                    "query": q,
                    "format": "json",
                    "resultType": "core",
                    "pageSize": str(page),
                    "cursorMark": cursor,
                    # deterministic ordering so cached runs are reproducible
                    "sort": "P_PDATE_D desc",
                },
            )
            results = data.get("resultList", {}).get("result", [])
            if not results:
                return
            for rec in results:
                ev = self._to_evidence(rec)
                if ev is None:
                    continue
                # belt-and-braces: never trust the server filter alone
                if not within_cutoff(ev.published_at, as_of):
                    continue
                seen += 1
                yield ev
                if seen >= limit:
                    return
            nxt = data.get("nextCursorMark")
            if not nxt or nxt == cursor:
                return
            cursor = nxt

    def hit_count(self, query_string: str) -> int:
        """Raw corpus hit count - used by the global background model."""
        data = self.client.get_json(
            BASE, {"query": query_string, "format": "json", "pageSize": "1"}
        )
        return int(data.get("hitCount", 0))

    # -- mapping ------------------------------------------------------------

    def _to_evidence(self, rec: dict[str, Any]) -> Evidence | None:
        published = parse_date(rec.get("firstPublicationDate")) or parse_date(
            str(rec.get("pubYear", ""))
        )
        if published is None:
            return None
        abstract = clean_text(rec.get("abstractText"))
        title = clean_text(rec.get("title"))
        if not title:
            return None

        source = rec.get("source", "MED")
        ext_id = rec.get("id") or rec.get("pmid") or rec.get("doi")
        if not ext_id:
            return None

        authors, institutions = self._people(rec)
        journal = (rec.get("journalInfo") or {}).get("journal", {}) or {}

        return Evidence(
            source_type=self.source_type,
            source_id=f"{source}:{ext_id}",
            title=title,
            abstract=abstract,
            published_at=published,
            url=f"https://europepmc.org/article/{source}/{ext_id}",
            venue=journal.get("title") or self.DEFAULT_VENUE.get(source, ""),
            authors=authors,
            institutions=institutions,
            meta={
                "doi": rec.get("doi", ""),
                "pmid": rec.get("pmid", ""),
                "cited_by": rec.get("citedByCount", 0),
                "epmc_source": source,
                # curated annotations kept, but normalisation decides whether to
                # trust them (they can be assigned after publication - see
                # normalize/annotations.py for the backtest-leak caveat).
                "mesh": self._mesh(rec),
                "chemicals": self._chemicals(rec),
            },
        )

    @staticmethod
    def _people(rec: dict[str, Any]) -> tuple[list[str], list[str]]:
        authors: list[str] = []
        institutions: list[str] = []
        for a in (rec.get("authorList") or {}).get("author", []) or []:
            name = a.get("fullName") or a.get("lastName")
            if name:
                authors.append(name)
            details = (a.get("authorAffiliationDetailsList") or {}).get(
                "authorAffiliation", []
            ) or []
            for d in details:
                aff = d.get("affiliation")
                if aff:
                    institutions.append(aff)
        if not institutions and rec.get("affiliation"):
            institutions.append(rec["affiliation"])
        return authors[:60], sorted(set(institutions))[:20]

    @staticmethod
    def _mesh(rec: dict[str, Any]) -> list[str]:
        return [
            h.get("descriptorName", "")
            for h in (rec.get("meshHeadingList") or {}).get("meshHeading", []) or []
            if h.get("descriptorName")
        ]

    @staticmethod
    def _chemicals(rec: dict[str, Any]) -> list[str]:
        return [
            c.get("name", "")
            for c in (rec.get("chemicalList") or {}).get("chemical", []) or []
            if c.get("name")
        ]

"""Focused second-pass ingestion for promising pairs.

The first sweep is anchored on a watchlist drug and is necessarily a *sample* of
that drug's literature - a few hundred of the most recent documents before the
cutoff. That is fine for proposing candidates and hopeless for measuring them:
the sample contained 2 sildenafil/PAH documents where the index at the same
cutoff held 15, which distorts the first-seen date, the growth ratio, the source
mix, and therefore the score.

So the pipeline runs in two passes, the way a radar works: sweep wide, then
stare at what moved.

  pass 1  drug-anchored sweep      -> candidate pairs
  pass 2  pair-anchored sweep      -> the real evidence behind each candidate

Pass 2 costs a handful of cached requests per candidate and is applied only to
pairs that already look interesting, so the wide sweep stays cheap.

Time-freezing is inherited: every query carries the same `as_of` cutoff.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ..models import Candidate, Evidence, SourceType
from .base import HttpClient, TopicQuery
from .clinicaltrials import ClinicalTrialsAdapter
from .europepmc import EuropePmcAdapter


@dataclass
class FocusReport:
    pairs_examined: int = 0
    documents_added: int = 0
    per_source: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


class PairFocusedSweep:
    """Fetches the evidence that actually mentions both members of a pair."""

    def __init__(
        self,
        client: HttpClient,
        per_pair_limit: int = 60,
        source_types: tuple[SourceType, ...] = (
            SourceType.LITERATURE,
            SourceType.PREPRINT,
            SourceType.PATENT,
        ),
        include_trials: bool = True,
    ) -> None:
        self.client = client
        self.per_pair_limit = per_pair_limit
        self.epmc = {st: EuropePmcAdapter(client, st) for st in source_types}
        self.trials = ClinicalTrialsAdapter(client) if include_trials else None

    def augment(
        self,
        candidates: list[Candidate],
        as_of: datetime | None = None,
        max_pairs: int = 40,
    ) -> tuple[list[Evidence], FocusReport]:
        """Return the extra evidence found for the given candidate pairs."""
        report = FocusReport()
        found: dict[str, Evidence] = {}

        for cand in candidates[:max_pairs]:
            report.pairs_examined += 1
            drug, disease = cand.drug.name, cand.disease.name

            for st, adapter in self.epmc.items():
                query = self._pair_query(adapter, drug, disease, as_of)
                try:
                    for ev in self._fetch_raw(adapter, query):
                        found.setdefault(ev.evidence_id, ev)
                        report.per_source[st.value] = report.per_source.get(st.value, 0) + 1
                except Exception as exc:  # noqa: BLE001
                    report.errors.append(f"{adapter.name}[{drug}|{disease}]: {exc}")

            if self.trials is not None:
                try:
                    for ev in self.trials.fetch_all_terms(
                        [drug, disease],
                        as_of=as_of,
                        limit=min(self.per_pair_limit, 25),
                    ):
                        found.setdefault(ev.evidence_id, ev)
                        report.per_source["trial"] = report.per_source.get("trial", 0) + 1
                except Exception as exc:  # noqa: BLE001
                    report.errors.append(f"trials[{drug}|{disease}]: {exc}")

        report.documents_added = len(found)
        return list(found.values()), report

    # -- internals ----------------------------------------------------------

    @staticmethod
    def _pair_query(adapter: EuropePmcAdapter, drug: str, disease: str,
                    as_of: datetime | None) -> str:
        """Both terms required, rather than the OR the wide sweep uses."""
        single = adapter.build_query(TopicQuery([drug]), as_of)
        return single.replace(
            f'(TITLE_ABS:"{drug}")',
            f'(TITLE_ABS:"{drug}") AND (TITLE_ABS:"{disease}")',
            1,
        )

    def _fetch_raw(self, adapter: EuropePmcAdapter, query: str):
        """Run a prepared query string through the adapter's paging + mapping."""
        from .europepmc import BASE

        cursor = "*"
        seen = 0
        while seen < self.per_pair_limit:
            page = min(adapter.page_size, self.per_pair_limit - seen)
            data = self.client.get_json(
                BASE,
                {
                    "query": query,
                    "format": "json",
                    "resultType": "core",
                    "pageSize": str(page),
                    "cursorMark": cursor,
                    "sort": "P_PDATE_D desc",
                },
            )
            results = data.get("resultList", {}).get("result", []) or []
            if not results:
                return
            for rec in results:
                ev = adapter._to_evidence(rec)   # noqa: SLF001 - same package
                if ev is None:
                    continue
                seen += 1
                yield ev
                if seen >= self.per_pair_limit:
                    return
            nxt = data.get("nextCursorMark")
            if not nxt or nxt == cursor:
                return
            cursor = nxt

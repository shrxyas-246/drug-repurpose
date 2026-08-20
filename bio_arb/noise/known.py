"""Known-relationship filtering.

A drug's approved indication is not a repurposing discovery. If "sildenafil ->
erectile dysfunction" surfaces as a novel signal, the detector is broken.

The subtle part is **time**. A naive filter asks "is this pair known?" using
today's knowledge. In a backtest that is a leak in the *pessimistic* direction:
today's FDA label for thalidomide lists multiple myeloma, so a naive filter would
suppress the exact pair the 1998 backtest is trying to recover, and the run would
silently score a miss. Every provider therefore declares whether it can answer
"was this known *as of* date D", and backtests use only providers that can.

Providers
---------
CuratedIndications   time-aware. Hand-compiled public approval records with the
                     year each indication became recognised. Seed data - see the
                     header of data/reference/known_indications.tsv for its
                     provenance and limits.
TrialDerivedKnown    time-aware. A phase 3/4 trial of exactly this pair,
                     registered before the cutoff, means the indication was
                     already being pursued - not a fresh hypothesis.
FdaLabelIndications  live only. openFDA drug labels; reflects current labelling,
                     so it is excluded from backtests.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Protocol

from ..config import REFERENCE
from ..models import Candidate, Evidence, EntityKind, SourceType


@dataclass
class KnownVerdict:
    known: bool
    provider: str = ""
    detail: str = ""
    known_since: int | None = None


class KnownProvider(Protocol):
    name: str
    supports_as_of: bool

    def check(self, candidate: Candidate, as_of: datetime | None) -> KnownVerdict: ...


# ---------------------------------------------------------------------------

class CuratedIndications:
    """Hand-compiled approved-indication table with recognition years."""

    name = "curated"
    supports_as_of = True

    def __init__(self, path: Path | None = None, lexicon=None) -> None:
        self.path = path or REFERENCE / "known_indications.tsv"
        self.lexicon = lexicon
        # (drug_id, disease_id) -> year  and  (drug_name, disease_name) -> year
        self.by_id: dict[tuple[str, str], int] = {}
        self.by_name: dict[tuple[str, str], int] = {}
        self.rows = 0
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        with self.path.open(encoding="utf-8") as fh:
            for row in csv.DictReader(
                (line for line in fh if not line.startswith("#")), delimiter="\t"
            ):
                drug = (row.get("drug") or "").strip().lower()
                disease = (row.get("disease") or "").strip().lower()
                if not drug or not disease:
                    continue
                try:
                    year = int((row.get("known_since") or "0").strip())
                except ValueError:
                    year = 0
                self.by_name[(drug, disease)] = year
                self.rows += 1
                if self.lexicon is not None:
                    # curated rows are lowercase by construction, so the lookup
                    # must not demand the ontology's original casing
                    d = self.lexicon.resolve(
                        drug, EntityKind.DRUG, case_insensitive=True
                    )
                    s = self.lexicon.resolve(
                        disease, EntityKind.DISEASE, case_insensitive=True
                    )
                    if d and s:
                        self.by_id[(d.id, s.id)] = year

    def check(self, candidate: Candidate, as_of: datetime | None) -> KnownVerdict:
        cutoff_year = (as_of or datetime.now(timezone.utc)).year
        for key, year in (
            ((candidate.drug.id, candidate.disease.id), self.by_id.get(
                (candidate.drug.id, candidate.disease.id))),
            ((candidate.drug.name.lower(), candidate.disease.name.lower()), self.by_name.get(
                (candidate.drug.name.lower(), candidate.disease.name.lower()))),
        ):
            if year is None:
                continue
            # year 0 means "known, date unrecorded" -> treat as always known
            if year == 0 or year <= cutoff_year:
                return KnownVerdict(
                    True, self.name, f"{key[0]} -> {key[1]} known since {year or 'n/a'}", year
                )
        return KnownVerdict(False, self.name)


# ---------------------------------------------------------------------------

class TrialDerivedKnown:
    """Late-phase trials registered before the cutoff mark an established pair."""

    name = "trials"
    supports_as_of = True

    def __init__(self, evidence: Iterable[Evidence], min_phase_rank: int = 4) -> None:
        self.min_phase_rank = min_phase_rank
        # (drug_id, disease_id) -> earliest late-phase registration date
        self.pairs: dict[tuple[str, str], datetime] = {}
        for ev in evidence:
            if ev.source_type is not SourceType.TRIAL:
                continue
            if int(ev.meta.get("phase_rank", 0)) < min_phase_rank:
                continue
            drugs = {m.entity.id for m in ev.mentions if m.entity.kind is EntityKind.DRUG}
            diseases = {m.entity.id for m in ev.mentions if m.entity.kind is EntityKind.DISEASE}
            for d in drugs:
                for s in diseases:
                    prev = self.pairs.get((d, s))
                    if prev is None or ev.published_at < prev:
                        self.pairs[(d, s)] = ev.published_at

    def check(self, candidate: Candidate, as_of: datetime | None) -> KnownVerdict:
        when = self.pairs.get((candidate.drug.id, candidate.disease.id))
        if when is None:
            return KnownVerdict(False, self.name)
        if as_of is not None and when > as_of:
            return KnownVerdict(False, self.name)
        return KnownVerdict(
            True, self.name,
            f"phase>={self.min_phase_rank} trial registered {when.date()}",
            when.year,
        )


# ---------------------------------------------------------------------------

class FdaLabelIndications:
    """openFDA label indications. Live mode only - reflects current labelling."""

    name = "fda_label"
    supports_as_of = False
    BASE = "https://api.fda.gov/drug/label.json"

    def __init__(self, client, lexicon) -> None:
        self.client = client
        self.lexicon = lexicon
        self._cache: dict[str, set[str]] = {}

    def _indications(self, drug_name: str) -> set[str]:
        if drug_name in self._cache:
            return self._cache[drug_name]
        found: set[str] = set()
        try:
            data = self.client.get_json(
                self.BASE,
                {"search": f'openfda.generic_name:"{drug_name}"', "limit": "5"},
            )
            for res in data.get("results", []) or []:
                for blob in res.get("indications_and_usage", []) or []:
                    for m in self.lexicon.match(blob):
                        if m.entity.kind is EntityKind.DISEASE:
                            found.add(m.entity.id)
        except Exception:
            # openFDA answers 404 for "no results"; absence of a label is not
            # evidence the pair is novel, so fail open and record nothing.
            pass
        self._cache[drug_name] = found
        return found

    def check(self, candidate: Candidate, as_of: datetime | None) -> KnownVerdict:
        if as_of is not None:
            return KnownVerdict(False, self.name, "skipped: not time-aware")
        if candidate.disease.id in self._indications(candidate.drug.name):
            return KnownVerdict(True, self.name, "listed in current FDA labelling")
        return KnownVerdict(False, self.name)


# ---------------------------------------------------------------------------

@dataclass
class KnownFilter:
    """Runs the providers in order and reports which one fired."""

    providers: list[KnownProvider] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def usable(self, as_of: datetime | None) -> list[KnownProvider]:
        if as_of is None:
            return list(self.providers)
        return [p for p in self.providers if p.supports_as_of]

    def check(self, candidate: Candidate, as_of: datetime | None = None) -> KnownVerdict:
        for provider in self.usable(as_of):
            verdict = provider.check(candidate, as_of)
            if verdict.known:
                self.counts[provider.name] = self.counts.get(provider.name, 0) + 1
                return verdict
        return KnownVerdict(False)

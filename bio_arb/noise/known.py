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
ReferenceIndications the real reference layer: an indexed lookup over the
                     imported indication store (Open Targets / ChEMBL, plus the
                     curated overlay), keyed on canonical RxNorm and MONDO ids.
                     See the `UndatedPolicy` note below for how it handles time.
CuratedIndications   time-aware. Hand-compiled public approval records with the
                     year each indication became recognised. Seed data - see the
                     header of data/reference/known_indications.tsv for its
                     provenance and limits. Superseded by ReferenceIndications
                     for live use; retained because it is the only *dated*
                     source and so the only one a strict backtest may use.
TrialDerivedKnown    time-aware. A phase 3/4 trial of exactly this pair,
                     registered before the cutoff, means the indication was
                     already being pursued - not a fresh hypothesis.
FdaLabelIndications  live only. openFDA drug labels; reflects current labelling,
                     so it is excluded from backtests.

The undated-reference problem
-----------------------------
No public indication reference of usable scale dates its assertions at the
indication level. Open Targets and ChEMBL both say *that* a drug treats a
disease, never *since when*. That leaves an unavoidable choice inside a
backtest, and rather than bury it, the policy is an explicit setting:

  SUPPRESS_ALL   any reference hit suppresses. Correct for live operation,
                 where "is this known?" means "known now". Inside a backtest it
                 is anachronistic: it suppresses a pair at 1998 on the strength
                 of a 2024 reference. Note the direction of that error - it can
                 only cause misses, never a fabricated recovery.
  APPROVED_ONLY  undated rows suppress only when the reference records an
                 approved indication, ignoring phase-1 speculation. Still
                 anachronistic, but confined to relationships that really did
                 become standard of care.
  DATED_ONLY     only rows carrying an indication-level year suppress, compared
                 against the cutoff. The only strictly leak-free policy, and
                 therefore the default whenever `as_of` is set.

The backtest reports results under more than one policy, because the honest
answer to "does the reference layer help?" depends on this choice and hiding it
would make the numbers meaningless.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from enum import Enum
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




class UndatedPolicy(str, Enum):
    """What an undated reference assertion may do. See the module docstring."""

    SUPPRESS_ALL = "suppress_all"
    APPROVED_ONLY = "approved_only"
    DATED_ONLY = "dated_only"


class ReferenceIndications:
    """Indexed lookup over the imported indication reference.

    Deterministic by construction: a candidate is reduced to its canonical
    (drug_id, disease_id) pair, that pair is looked up, and the verdict is a
    function of the rows returned. No string comparison, no heuristics.

    Ontology neighbours are consulted because the normaliser rolls disease
    mentions up one level: a candidate may sit at "pulmonary hypertension"
    while the reference records the approval against its child "pulmonary
    arterial hypertension". Matching only the exact pair would let the parent
    candidate through as though it were novel. Every neighbour match records
    which relation produced it.
    """

    name = "reference"
    supports_as_of = True

    def __init__(
        self,
        index: dict | None = None,
        store=None,
        lexicon=None,
        undated_policy: UndatedPolicy = UndatedPolicy.SUPPRESS_ALL,
        use_ontology_neighbours: bool = True,
    ) -> None:
        if index is None:
            if store is None:
                from ..storage.reference_db import IndicationReferenceStore

                store = IndicationReferenceStore()
            index = store.load_all()
        self.index = index
        self.lexicon = lexicon
        self.undated_policy = UndatedPolicy(undated_policy)
        self.use_ontology_neighbours = use_ontology_neighbours
        self.stats: dict[str, int] = {}

    # -- lookup ------------------------------------------------------------

    def _neighbours(self, disease_id: str) -> list[tuple[str, str]]:
        """(disease_id, relation) pairs to try, nearest first."""
        out = [(disease_id, "exact")]
        if not (self.use_ontology_neighbours and self.lexicon is not None):
            return out
        entity = self.lexicon.by_id.get(disease_id)
        if entity is None:
            return out
        for parent in self.lexicon.parents_of(entity):
            out.append((parent.id, f"parent {parent.name}"))
        for child in self.lexicon.children_of(entity):
            out.append((child.id, f"child {child.name}"))
        return out

    def check(self, candidate: Candidate, as_of: datetime | None) -> KnownVerdict:
        # The policy is whatever the caller chose at construction time. It is not
        # adjusted here: a filter that quietly changed its own rules depending on
        # its argument would not be the deterministic component this needs to be.
        policy = self.undated_policy
        cutoff_year = (as_of or datetime.now(timezone.utc)).year

        for disease_id, relation in self._neighbours(candidate.disease.id):
            rows = self.index.get((candidate.drug.id, disease_id), [])
            for row in sorted(rows, key=lambda r: -(r.max_phase or 0)):
                verdict = self._verdict_for(row, relation, policy, cutoff_year, as_of)
                if verdict is not None:
                    self.stats[row.source] = self.stats.get(row.source, 0) + 1
                    return verdict
        return KnownVerdict(False, self.name)

    def _verdict_for(self, row, relation, policy, cutoff_year, as_of):
        via = "" if relation == "exact" else f" via {relation}"
        provenance = (
            f"{row.source} {row.relationship_type}"
            f"{f' [{row.source_drug_id}/{row.source_disease_id}]' if row.source_drug_id else ''}"
            f"{via}"
        )
        if row.known_since is not None:
            if row.known_since <= cutoff_year:
                return KnownVerdict(
                    True, self.name,
                    f"{provenance}, known since {row.known_since}",
                    row.known_since,
                )
            return None                      # dated, but not yet known at the cutoff

        if policy is UndatedPolicy.DATED_ONLY:
            return None
        if policy is UndatedPolicy.APPROVED_ONLY:
            if row.relationship_type != "approved_indication":
                return None
        return KnownVerdict(
            True, self.name, f"{provenance}, undated ({policy.value})", None
        )

    def with_policy(self, policy: UndatedPolicy) -> "ReferenceIndications":
        """The same loaded index under a different policy, sharing no state.

        Used by the backtest to measure the same run under more than one
        assumption without paying to load the reference again.
        """
        return ReferenceIndications(
            index=self.index,
            lexicon=self.lexicon,
            undated_policy=policy,
            use_ontology_neighbours=self.use_ontology_neighbours,
        )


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
    """Runs the providers in order and reports which one fired.

    `counts` is per provider and `reasons` keeps one worked example per
    provider, so a run can always answer "what suppressed this pair, and on
    whose authority" without re-running anything.
    """

    providers: list[KnownProvider] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)
    checked: int = 0

    def usable(self, as_of: datetime | None) -> list[KnownProvider]:
        if as_of is None:
            return list(self.providers)
        return [p for p in self.providers if p.supports_as_of]

    def check(self, candidate: Candidate, as_of: datetime | None = None) -> KnownVerdict:
        self.checked += 1
        for provider in self.usable(as_of):
            verdict = provider.check(candidate, as_of)
            if verdict.known:
                self.counts[provider.name] = self.counts.get(provider.name, 0) + 1
                self.reasons.setdefault(
                    provider.name,
                    f"{candidate.drug.name} -> {candidate.disease.name}: {verdict.detail}",
                )
                return verdict
        return KnownVerdict(False)

    def metrics(self) -> dict:
        """Suppression accounting, for the run report and the backtest."""
        detail: dict[str, int] = {}
        for provider in self.providers:
            stats = getattr(provider, "stats", None)
            if isinstance(stats, dict):
                for source, count in stats.items():
                    detail[f"{provider.name}:{source}"] = count
        return {
            "candidates_checked": self.checked,
            "suppressed_total": sum(self.counts.values()),
            "by_provider": dict(self.counts),
            "by_reference_source": detail,
            "examples": dict(self.reasons),
            "providers_active": [p.name for p in self.providers],
        }

"""Enrichment over chance.

The question is never "did these two entities appear together?" - in a corpus
assembled by searching for a drug, everything appears together. The question is
"did they appear together substantially more often than the background predicts?"

Model. For a corpus of N documents, with the drug in K documents, the disease in
n documents, and both in a documents, the null hypothesis is that the a
co-occurrences are drawn without replacement from the corpus:

    expected = K * n / N
    ratio    = a / expected                (fold enrichment)
    pmi      = log2(ratio)                 (pointwise mutual information)
    p        = P(X >= a),  X ~ Hypergeometric(N, K, n)

The hypergeometric survival function is the exact test for this design, which is
why it is used instead of a normal approximation: co-occurrence counts are small
and skewed, and a normal approximation would over-report significance exactly
where we care most.

Two background models are offered:

* `LocalCorpusBackground` - counts within what we ingested. Cheap, always
  available, but the corpus was assembled by querying for our anchor terms, so
  it is a biased sample and its absolute p-values are optimistic.
* `EuropePmcBackground` - counts from the whole Europe PMC index, date-filtered
  to the `as_of` cutoff. Far more honest, costs one HTTP request per count, and
  is cached. This is the one to use for backtests.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from scipy.stats import hypergeom

from ..models import Candidate, EnrichmentStat, EntityRef


class Background(Protocol):
    """Supplies the document counts the enrichment test needs.

    All four counts - N, K, n and the observed co-occurrence a - must come from
    the SAME universe. Mixing a locally-sampled `a` with globally-measured K and
    n is the mistake that made a real signal look like anti-enrichment: our
    120-document sample of sildenafil contained 2 papers also mentioning
    pulmonary arterial hypertension, while the full index at the same cutoff
    held 15 against K=1420 and n=983. A ratio built from 2/1420 is meaningless.
    Hence `pair_count` lives on the background, not on the candidate.
    """

    name: str

    def corpus_size(self) -> int: ...

    def entity_count(self, entity: EntityRef) -> int: ...

    def pair_count(self, candidate: Candidate) -> int: ...


@dataclass
class LocalCorpusBackground:
    """Counts taken from the ingested corpus itself."""

    index: "object"                      # candidates.generate.CorpusIndex
    name: str = "local"

    def corpus_size(self) -> int:
        return int(getattr(self.index, "n_docs", 0))

    def entity_count(self, entity: EntityRef) -> int:
        return int(self.index.count(entity.id))  # type: ignore[attr-defined]

    def pair_count(self, candidate: Candidate) -> int:
        """Distinct documents in the ingested corpus supporting the pair."""
        return len(set(candidate.evidence_ids))


class EuropePmcBackground:
    """Global background from Europe PMC hit counts, frozen at `as_of`.

    Every count is a real query against the live index; results are cached by the
    HTTP layer so a backtest re-run costs nothing.
    """

    name = "europepmc"

    # Europe PMC total indexed records; only used if the wildcard count fails.
    _FALLBACK_CORPUS = 45_000_000

    def __init__(self, adapter, as_of: datetime | None = None) -> None:
        self.adapter = adapter                # ingest.europepmc.EuropePmcAdapter
        self.as_of = as_of or datetime.now(timezone.utc)
        self._corpus: int | None = None
        self._counts: dict[str, int] = {}
        self._pair_counts: dict[str, int] = {}

    def _date_clause(self) -> str:
        return f"(FIRST_PDATE:[1900-01-01 TO {self.as_of.strftime('%Y-%m-%d')}])"

    def corpus_size(self) -> int:
        """Documents in the whole index at the cutoff.

        The date clause is used ALONE. Combining it with a match-all term does
        not work here: `(*:*) AND (FIRST_PDATE:...)` returns 526,628 for a 2003
        cutoff where the bare date range returns 18,447,810, and the wrong N
        inflates every expected count, which in turn deflated every enrichment
        ratio far enough to suppress genuine signals (sildenafil/PAH came out at
        0.75x instead of ~198x). Verified against the live API.
        """
        if self._corpus is None:
            try:
                self._corpus = self.adapter.hit_count(self._date_clause())
            except Exception:
                self._corpus = 0
            if not self._corpus:
                self._corpus = self._FALLBACK_CORPUS
        return self._corpus

    def entity_count(self, entity: EntityRef) -> int:
        if entity.id not in self._counts:
            self._counts[entity.id] = self._count(self._term_clause(entity.name))
        return self._counts[entity.id]

    def pair_count(self, candidate: Candidate) -> int:
        """Documents in the whole index mentioning both, at the cutoff.

        One cached request per pair. This is the numerator that belongs with
        this background's denominators.
        """
        key = candidate.pair_id
        if key not in self._pair_counts:
            clause = (
                f"{self._term_clause(candidate.drug.name)} AND "
                f"{self._term_clause(candidate.disease.name)}"
            )
            self._pair_counts[key] = self._count(clause)
        return self._pair_counts[key]

    @staticmethod
    def _term_clause(name: str) -> str:
        return f'(TITLE_ABS:"{name.replace(chr(34), "")}")'

    def _count(self, clause: str) -> int:
        try:
            return self.adapter.hit_count(f"{clause} AND {self._date_clause()}")
        except Exception:
            # a failed count must not silently become "enriched"; zero makes the
            # pair fail the ratio test rather than pass it
            return 0


    def warm(self, candidates: list[Candidate], workers: int = 6) -> int:
        """Fetch every count a batch of candidates needs, concurrently.

        Sequentially this is the slowest part of a run by a wide margin: one
        request per pair plus one per distinct entity, each paced by the polite
        delay. Fetching them in parallel turns a quarter-hour run into a couple
        of minutes, and the results land in the same caches the serial path
        uses, so the arithmetic downstream is identical.
        """
        self.corpus_size()
        entities = {}
        for c in candidates:
            entities[c.drug.id] = c.drug
            entities[c.disease.id] = c.disease
        todo_entities = [e for eid, e in entities.items() if eid not in self._counts]
        todo_pairs = [c for c in candidates if c.pair_id not in self._pair_counts]

        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(self.entity_count, todo_entities))
            list(pool.map(self.pair_count, todo_pairs))
        return len(todo_entities) + len(todo_pairs)


def enrichment_for(
    candidate: Candidate,
    background: Background,
    observed: int | None = None,
) -> EnrichmentStat:
    """Compute the enrichment statistics for one candidate pair.

    `observed` is normally left to the background so that numerator and
    denominators agree; pass it only when you are deliberately testing a count.
    """
    a = observed if observed is not None else background.pair_count(candidate)
    N = max(background.corpus_size(), 1)
    K = background.entity_count(candidate.drug)
    n = background.entity_count(candidate.disease)

    # An entity cannot appear in fewer documents than the pair does; local counts
    # can lag when a document was skipped, so clamp rather than emit nonsense.
    K = max(K, a)
    n = max(n, a)
    N = max(N, K, n, a)

    expected = (K * n) / N if N else 0.0
    if expected <= 0:
        return EnrichmentStat(
            observed=a, expected=0.0, ratio=0.0, pmi=float("-inf"), p_value=1.0,
            background=background.name, n_corpus=N, n_drug=K, n_disease=n,
        )

    ratio = a / expected
    pmi = math.log2(ratio) if ratio > 0 else float("-inf")
    # P(X >= a) = sf(a - 1)
    p_value = float(hypergeom.sf(a - 1, N, K, n))

    return EnrichmentStat(
        observed=a,
        expected=expected,
        ratio=ratio,
        pmi=pmi,
        p_value=p_value,
        background=background.name,
        n_corpus=N,
        n_drug=K,
        n_disease=n,
    )

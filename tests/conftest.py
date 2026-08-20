"""Shared fixtures.

Unit tests build a tiny hand-made lexicon rather than loading the 200k-key
reference index: the tests should fail because the *logic* broke, not because a
vocabulary download changed under them.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from bio_arb.models import EntityKind, EntityRef, Evidence, SourceType
from bio_arb.normalize.lexicon import Lexicon
from bio_arb.normalize.normalizer import Normalizer

UTC = timezone.utc


def ref(id_: str, kind: EntityKind, name: str) -> EntityRef:
    return EntityRef(id=id_, kind=kind, name=name)


SILDENAFIL = ref("RXCUI:136411", EntityKind.DRUG, "sildenafil")
THALIDOMIDE = ref("RXCUI:10432", EntityKind.DRUG, "thalidomide")
PAH = ref("MONDO:0015924", EntityKind.DISEASE, "pulmonary arterial hypertension")
MYELOMA = ref("MONDO:0009693", EntityKind.DISEASE, "multiple myeloma")
ALS = ref("MONDO:0004976", EntityKind.DISEASE, "amyotrophic lateral sclerosis")
TP53 = ref("HGNC:11998", EntityKind.GENE, "TP53")
ERMAP = ref("HGNC:15743", EntityKind.GENE, "ERMAP")


@pytest.fixture
def lexicon() -> Lexicon:
    lex = Lexicon()
    lex.add(SILDENAFIL, "sildenafil")
    lex.add(SILDENAFIL, "Viagra", is_canonical=False)
    lex.add(THALIDOMIDE, "thalidomide")
    lex.add(PAH, "pulmonary arterial hypertension")
    lex.add(PAH, "PAH", is_canonical=False)
    lex.add(MYELOMA, "multiple myeloma")
    lex.add(ALS, "amyotrophic lateral sclerosis")
    lex.add(ALS, "ALS", is_canonical=False)
    lex.add(TP53, "TP53")
    lex.add(ERMAP, "ERMAP")
    lex.add(ERMAP, "SC", is_canonical=False)      # the short-alias trap
    return lex


@pytest.fixture
def normalizer(lexicon: Lexicon) -> Normalizer:
    return Normalizer(lexicon)


def make_evidence(
    title: str,
    abstract: str = "",
    source_type: SourceType = SourceType.LITERATURE,
    source_id: str | None = None,
    days_ago: int = 30,
    venue: str = "Journal A",
    authors: list[str] | None = None,
    institutions: list[str] | None = None,
    meta: dict | None = None,
    now: datetime | None = None,
) -> Evidence:
    now = now or datetime(2024, 1, 1, tzinfo=UTC)
    return Evidence(
        source_type=source_type,
        source_id=source_id or f"TEST:{abs(hash((title, source_type.value))) % 10**8}",
        title=title,
        abstract=abstract,
        published_at=now - timedelta(days=days_ago),
        venue=venue,
        authors=authors or ["Smith J"],
        institutions=institutions or ["University of Testing"],
        meta=meta or {},
    )


class FakeBackground:
    """Deterministic counts so enrichment tests do not touch the network."""

    name = "fake"

    def __init__(self, corpus: int, counts: dict[str, int], pairs: dict[str, int]) -> None:
        self._corpus = corpus
        self._counts = counts
        self._pairs = pairs

    def corpus_size(self) -> int:
        return self._corpus

    def entity_count(self, entity) -> int:
        return self._counts.get(entity.id, 1)

    def pair_count(self, candidate) -> int:
        return self._pairs.get(candidate.pair_id, len(set(candidate.evidence_ids)))

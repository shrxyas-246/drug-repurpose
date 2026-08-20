"""Internal data contracts.

These dataclasses are the single source of truth for what flows between stages.
JSON shapes match the frontend/Go contract in the build brief section 8.
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class SourceType(str, Enum):
    """Distinct *kinds* of evidence. The diversity gate counts these, not documents."""

    PREPRINT = "preprint"
    LITERATURE = "literature"      # peer-reviewed, indexed (Europe PMC / PubMed)
    TRIAL = "trial"                # ClinicalTrials.gov registration
    PATENT = "patent"              # Europe PMC patent records (SRC:PAT)
    CONFERENCE = "conference"      # manually curated; see brief s13
    DEMO = "demo"                  # injected demo evidence, never counted as real

    @property
    def is_real(self) -> bool:
        return self is not SourceType.DEMO


class EntityKind(str, Enum):
    DRUG = "drug"
    DISEASE = "disease"
    GENE = "gene"
    PROTEIN = "protein"
    PATHWAY = "pathway"


class SignalStatus(str, Enum):
    CANDIDATE = "candidate"        # generated, not yet through the gates
    SUPPRESSED_KNOWN = "suppressed_known"
    SUPPRESSED_ENRICHMENT = "suppressed_enrichment"
    SUPPRESSED_DIVERSITY = "suppressed_diversity"
    SUPPRESSED_SCORE = "suppressed_score"
    SURFACED = "surfaced"


class Stance(str, Enum):
    SUPPORTING = "supporting"
    NEUTRAL = "neutral"
    CONTRADICTING = "contradicting"


class Feedback(str, Enum):
    CONFIRM = "confirm"
    REJECT = "reject"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True)
class EntityRef:
    """A *normalized* entity. `id` is a curie-style id from the reference lexicon."""

    id: str                        # e.g. DRUG:sildenafil, MONDO:0005044
    kind: EntityKind
    name: str                      # canonical display name

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind.value, "name": self.name}


@dataclass(frozen=True)
class EntityMention:
    """A surface form found in text and the entity it resolved to."""

    entity: EntityRef
    surface: str
    start: int
    end: int
    section: str = "abstract"      # title | abstract | intervention | condition
    negated: bool = False

    def to_json(self) -> dict[str, Any]:
        return {
            "entity": self.entity.to_json(),
            "surface": self.surface,
            "start": self.start,
            "end": self.end,
            "section": self.section,
            "negated": self.negated,
        }


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@dataclass
class Evidence:
    """One real document/record from one source.

    `source_id` MUST be a real external identifier (PMID, DOI, NCT id, ...) unless
    source_type is DEMO. Fabricating evidence is a hard project rule.
    """

    source_type: SourceType
    source_id: str
    title: str
    abstract: str
    published_at: datetime
    url: str = ""
    venue: str = ""                                  # journal / server / registry
    authors: list[str] = field(default_factory=list)
    institutions: list[str] = field(default_factory=list)
    mentions: list[EntityMention] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)  # phase, status, etc.
    evidence_id: str = ""

    def __post_init__(self) -> None:
        self.published_at = _utc(self.published_at)
        if not self.evidence_id:
            self.evidence_id = self.deterministic_id()

    def deterministic_id(self) -> str:
        """Stable UUID from (source_type, source_id) so re-ingestion dedupes."""
        key = f"{self.source_type.value}:{self.source_id}"
        return str(uuid.UUID(hashlib.sha1(key.encode()).hexdigest()[:32]))

    @property
    def text(self) -> str:
        return f"{self.title}\n{self.abstract}"

    def entities(self, kind: EntityKind | None = None) -> set[EntityRef]:
        """All entities mentioned, negated or not.

        A negated mention is still a mention: "drug X showed no benefit in Y" is
        evidence *about* the X-Y pair and belongs in the corpus counts. Whether
        it argues for or against the pair is a stance question, handled as a
        score penalty in noise/stance.py rather than by deleting the mention.
        """
        return {
            m.entity for m in self.mentions
            if kind is None or m.entity.kind is kind
        }

    def to_json(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "source_type": self.source_type.value,
            "source_id": self.source_id,
            "title": self.title,
            "abstract": self.abstract,
            "published_at": self.published_at.isoformat(),
            "venue": self.venue,
            "authors": self.authors,
            "institutions": self.institutions,
            "entities": {
                "drugs": sorted(e.name for e in self.entities(EntityKind.DRUG)),
                "diseases": sorted(e.name for e in self.entities(EntityKind.DISEASE)),
                "genes": sorted(e.name for e in self.entities(EntityKind.GENE)),
                "proteins": sorted(e.name for e in self.entities(EntityKind.PROTEIN)),
                "pathways": sorted(e.name for e in self.entities(EntityKind.PATHWAY)),
            },
            "url": self.url,
            "meta": self.meta,
        }


@dataclass
class Candidate:
    """A drug-disease pair that co-occurs at least once. Pre-filtering."""

    drug: EntityRef
    disease: EntityRef
    evidence_ids: list[str] = field(default_factory=list)
    source_types: set[SourceType] = field(default_factory=set)
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None

    @property
    def pair_id(self) -> str:
        return f"{self.drug.id}|{self.disease.id}"

    @property
    def n_evidence(self) -> int:
        return len(self.evidence_ids)


@dataclass
class EnrichmentStat:
    """Background-corrected co-occurrence statistics. Never raw counts."""

    observed: int
    expected: float
    ratio: float                   # observed / expected
    pmi: float                     # log2 ratio
    p_value: float                 # hypergeometric survival P(X >= observed)
    q_value: float = 1.0           # Benjamini-Hochberg adjusted
    background: str = "local"      # which background model produced this
    n_corpus: int = 0
    n_drug: int = 0
    n_disease: int = 0

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ScoreBreakdown:
    """Every component that produced a score, so the score is inspectable."""

    novelty: float = 0.0
    biological_relevance: float = 0.0
    evidence_diversity: float = 0.0
    recency_velocity: float = 0.0
    clinical_momentum: float = 0.0
    contradiction_penalty: float = 0.0
    total: float = 0.0
    weights: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Signal:
    drug: EntityRef
    disease: EntityRef
    status: SignalStatus
    score: float
    breakdown: ScoreBreakdown
    enrichment: EnrichmentStat | None
    evidence_ids: list[str]
    source_types: list[SourceType]
    first_seen_at: datetime
    last_updated_at: datetime
    evidence_growth: float = 0.0
    suppression_reason: str = ""
    signal_id: str = ""

    def __post_init__(self) -> None:
        if not self.signal_id:
            key = f"{self.drug.id}|{self.disease.id}"
            self.signal_id = str(uuid.UUID(hashlib.sha1(key.encode()).hexdigest()[:32]))

    @property
    def pair_id(self) -> str:
        return f"{self.drug.id}|{self.disease.id}"

    def to_json(self) -> dict[str, Any]:
        return {
            "signal_id": self.signal_id,
            "drug_id": self.drug.id,
            "drug": self.drug.name,
            "disease_id": self.disease.id,
            "disease": self.disease.name,
            "score": round(self.score, 2),
            "novelty": round(self.breakdown.novelty, 1),
            "biological_relevance": round(self.breakdown.biological_relevance, 1),
            "evidence_diversity": round(self.breakdown.evidence_diversity, 1),
            "clinical_momentum": round(self.breakdown.clinical_momentum, 1),
            "recency_velocity": round(self.breakdown.recency_velocity, 1),
            "contradiction_penalty": round(self.breakdown.contradiction_penalty, 1),
            "enrichment": round(self.enrichment.ratio, 2) if self.enrichment else None,
            "enrichment_p": self.enrichment.p_value if self.enrichment else None,
            "enrichment_q": self.enrichment.q_value if self.enrichment else None,
            "evidence_growth": round(self.evidence_growth, 3),
            "source_types": [s.value for s in self.source_types],
            "first_seen_at": self.first_seen_at.isoformat(),
            "last_updated_at": self.last_updated_at.isoformat(),
            "status": self.status.value,
            "suppression_reason": self.suppression_reason,
            "evidence_ids": self.evidence_ids,
            "breakdown": self.breakdown.to_json(),
        }


@dataclass
class Funnel:
    """The denominator. Every run reports one of these; demos must show it."""

    evidence_ingested: int = 0
    evidence_with_entities: int = 0
    pairs_evaluated: int = 0
    after_known_filter: int = 0
    after_diversity_gate: int = 0
    after_enrichment: int = 0
    after_score_threshold: int = 0
    surfaced: int = 0
    suppressed_known: int = 0
    suppressed_enrichment: int = 0
    suppressed_diversity: int = 0
    suppressed_score: int = 0

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    def render(self) -> str:
        return (
            f"  evidence ingested          : {self.evidence_ingested}\n"
            f"  evidence with >=1 entity   : {self.evidence_with_entities}\n"
            f"  candidate pairs evaluated  : {self.pairs_evaluated}\n"
            f"  after known-relationship   : {self.after_known_filter}"
            f"  (-{self.suppressed_known})\n"
            f"  after 2-source-type gate   : {self.after_diversity_gate}"
            f"  (-{self.suppressed_diversity})\n"
            f"  after enrichment filter    : {self.after_enrichment}"
            f"  (-{self.suppressed_enrichment})\n"
            f"  after score threshold      : {self.after_score_threshold}"
            f"  (-{self.suppressed_score})\n"
            f"  SURFACED                   : {self.surfaced}"
        )

"""Candidate generation: annotated evidence -> drug x disease pairs.

Two noise controls live here because they belong to generation, not scoring:

* **Negated mentions still create candidates, but are penalised later.** An
  earlier version deleted them here. That was wrong twice over: a negative
  result is genuinely evidence *about* a pair and belongs in the corpus counts,
  and mention-level negation misfires on safety and non-response prose
  ("patients who failed to respond to a home trial of sildenafil"). Stance is
  judged per document in noise/stance.py and applied as a score penalty, so a
  contradicted pair ranks low instead of vanishing silently.
* **Promiscuous documents are capped.** A review titled "Drug repurposing in
  oncology" may mention 40 drugs and 30 diseases; taken naively that is 1200
  candidate pairs from a single document, all of them noise, and every one of
  them inflates the co-occurrence counts that enrichment depends on. Documents
  above the cap contribute only their title-level entities, and if still too
  dense they are skipped and counted.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import product

from ..models import Candidate, Evidence, EntityKind, EntityRef, SourceType


@dataclass
class CorpusIndex:
    """Document-level counts. The denominator behind every enrichment figure."""

    n_docs: int = 0
    doc_count: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    entities: dict[str, EntityRef] = field(default_factory=dict)
    evidence_by_id: dict[str, Evidence] = field(default_factory=dict)

    def count(self, entity_id: str) -> int:
        return self.doc_count.get(entity_id, 0)


@dataclass
class GenerationStats:
    documents: int = 0
    documents_used: int = 0
    documents_skipped_promiscuous: int = 0
    documents_title_only: int = 0
    pairs_generated: int = 0
    pairs_unique: int = 0
    mentions_negated: int = 0


def _entities_by_kind(
    evidence: Evidence, kind: EntityKind, sections: set[str] | None = None
) -> set[EntityRef]:
    return {
        m.entity
        for m in evidence.mentions
        if m.entity.kind is kind
        and (sections is None or m.section in sections)
    }


def generate(
    evidence: list[Evidence],
    max_pairs_per_doc: int = 60,
    title_only_sections: tuple[str, ...] = ("title", "condition", "intervention"),
) -> tuple[dict[str, Candidate], CorpusIndex, GenerationStats]:
    """Return unique candidates, the corpus index, and what was thrown away."""
    stats = GenerationStats(documents=len(evidence))
    index = CorpusIndex(n_docs=len(evidence))
    candidates: dict[str, Candidate] = {}

    for ev in evidence:
        index.evidence_by_id[ev.evidence_id] = ev

        # entity document-frequency counts every mention, independent of
        # whether the document ends up contributing pairs
        for entity in ev.entities():
            index.doc_count[entity.id] += 1
            index.entities.setdefault(entity.id, entity)

        drugs = _entities_by_kind(ev, EntityKind.DRUG)
        diseases = _entities_by_kind(ev, EntityKind.DISEASE)
        stats.mentions_negated += sum(1 for m in ev.mentions if m.negated)

        if len(drugs) * len(diseases) > max_pairs_per_doc:
            focus = set(title_only_sections)
            drugs = _entities_by_kind(ev, EntityKind.DRUG, focus)
            diseases = _entities_by_kind(ev, EntityKind.DISEASE, focus)
            stats.documents_title_only += 1
            if len(drugs) * len(diseases) > max_pairs_per_doc:
                stats.documents_skipped_promiscuous += 1
                stats.documents_title_only -= 1
                continue

        if not drugs or not diseases:
            continue
        stats.documents_used += 1

        for drug, disease in product(sorted(drugs, key=lambda e: e.id),
                                     sorted(diseases, key=lambda e: e.id)):
            stats.pairs_generated += 1
            pair_id = f"{drug.id}|{disease.id}"
            cand = candidates.get(pair_id)
            if cand is None:
                cand = Candidate(drug=drug, disease=disease)
                candidates[pair_id] = cand
            cand.evidence_ids.append(ev.evidence_id)
            cand.source_types.add(ev.source_type)
            if cand.first_seen_at is None or ev.published_at < cand.first_seen_at:
                cand.first_seen_at = ev.published_at
            if cand.last_seen_at is None or ev.published_at > cand.last_seen_at:
                cand.last_seen_at = ev.published_at

    stats.pairs_unique = len(candidates)
    return candidates, index, stats


def pair_document_count(candidate: Candidate) -> int:
    """Distinct documents supporting the pair (evidence ids are unique per doc)."""
    return len(set(candidate.evidence_ids))

"""Evidence -> normalised entity mentions.

Two channels, in decreasing order of trust:

1. **Structured fields.** ClinicalTrials.gov states its conditions and
   interventions in dedicated fields. Resolving those is far more precise than
   reading prose, so they are used directly and tagged with their section.
2. **Dictionary scan of title + abstract**, with the ambiguity rules applied.

A third channel - Europe PMC's curated MeSH headings and chemical lists - is
available but **off by default in backtests**: MeSH indexing happens at or after
publication and terms are retrospectively revised, so trusting them would let
later knowledge leak backwards past the `as_of` cutoff and flatter the results.
`use_curated_annotations=True` is for live operation only.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..models import Evidence, EntityKind, EntityMention, EntityRef, SourceType
from .ambiguity import NEGATION_CUES, window_has_cue
from .lexicon import Lexicon


@dataclass
class NormalizationStats:
    documents: int = 0
    documents_with_entities: int = 0
    mentions: int = 0
    negated: int = 0
    from_structured_fields: int = 0
    from_curated_annotations: int = 0
    inferred_from_ontology: int = 0


class Normalizer:
    def __init__(
        self,
        lexicon: Lexicon,
        use_curated_annotations: bool = False,
        detect_negation: bool = True,
        rollup_disease_parents: bool = True,
    ) -> None:
        self.lexicon = lexicon
        self.use_curated_annotations = use_curated_annotations
        self.detect_negation = detect_negation
        self.rollup_disease_parents = rollup_disease_parents
        self.stats = NormalizationStats()

    # -- public -------------------------------------------------------------

    def annotate(self, evidence: Evidence) -> Evidence:
        """Attach mentions to one Evidence in place and return it."""
        mentions: dict[tuple[str, int, int], EntityMention] = {}

        title = evidence.title
        abstract = evidence.abstract
        offset = len(title) + 1                     # Evidence.text joins with \n

        for m in self.lexicon.match(title):
            mention = self._mention(m.entity, m.surface, m.start, m.end, "title", title)
            mentions[(m.entity.id, m.start, m.end)] = mention

        for m in self.lexicon.match(abstract):
            key = (m.entity.id, m.start + offset, m.end + offset)
            mentions[key] = self._mention(
                m.entity, m.surface, m.start + offset, m.end + offset, "abstract", abstract,
                cue_start=m.start, cue_end=m.end,
            )

        if evidence.source_type is SourceType.TRIAL:
            for mention in self._structured(evidence):
                mentions[(mention.entity.id, mention.start, mention.end)] = mention

        if self.use_curated_annotations:
            for mention in self._curated(evidence):
                mentions.setdefault((mention.entity.id, mention.start, mention.end), mention)

        if self.rollup_disease_parents:
            for mention in self._rolled_up(list(mentions.values())):
                mentions.setdefault(
                    (mention.entity.id, mention.start, mention.end), mention
                )

        evidence.mentions = sorted(mentions.values(), key=lambda x: (x.start, x.entity.id))

        self.stats.documents += 1
        self.stats.mentions += len(evidence.mentions)
        self.stats.negated += sum(1 for m in evidence.mentions if m.negated)
        if evidence.mentions:
            self.stats.documents_with_entities += 1
        return evidence

    def annotate_all(self, evidence: list[Evidence]) -> list[Evidence]:
        return [self.annotate(e) for e in evidence]

    # -- channels -----------------------------------------------------------

    def _mention(
        self,
        entity: EntityRef,
        surface: str,
        start: int,
        end: int,
        section: str,
        source_text: str,
        cue_start: int | None = None,
        cue_end: int | None = None,
    ) -> EntityMention:
        negated = False
        if self.detect_negation:
            negated = window_has_cue(
                source_text,
                cue_start if cue_start is not None else start,
                cue_end if cue_end is not None else end,
                NEGATION_CUES,
            )
        return EntityMention(
            entity=entity,
            surface=surface,
            start=start,
            end=end,
            section=section,
            negated=negated,
        )

    def _structured(self, evidence: Evidence) -> list[EntityMention]:
        """Registry fields: high-precision, no prose parsing needed."""
        out: list[EntityMention] = []
        pairs = (
            ("conditions", EntityKind.DISEASE, "condition"),
            ("interventions", EntityKind.DRUG, "intervention"),
        )
        for meta_key, kind, section in pairs:
            for raw in evidence.meta.get(meta_key, []) or []:
                entity = self._resolve_field(raw, kind)
                if entity is None:
                    continue
                out.append(
                    EntityMention(
                        entity=entity,
                        surface=raw,
                        start=-1,           # structured field, not a text offset
                        end=-1,
                        section=section,
                        negated=False,
                    )
                )
                self.stats.from_structured_fields += 1
        return out

    def _resolve_field(self, raw: str, kind: EntityKind) -> EntityRef | None:
        """Resolve a registry field, falling back to a scan of its wording.

        Trial fields are messy ("sildenafil citrate and questionaires"), so an
        exact resolve is tried first and a dictionary scan second.
        """
        direct = self.lexicon.resolve(raw, kind)
        if direct is not None:
            return direct
        best: EntityRef | None = None
        best_len = 0
        for m in self.lexicon.match(raw):
            if m.entity.kind is kind and len(m.surface) > best_len:
                best, best_len = m.entity, len(m.surface)
        return best

    def _rolled_up(self, mentions: list[EntityMention]) -> list[EntityMention]:
        """Add the immediate ontology parent of every disease mention.

        The specific term keeps its own mention; the parent gets one too, at the
        same offsets, marked `inferred` so it is distinguishable downstream.
        """
        out: list[EntityMention] = []
        for m in mentions:
            if m.entity.kind is not EntityKind.DISEASE or m.section == "inferred":
                continue
            for parent in self.lexicon.parents_of(m.entity):
                out.append(
                    EntityMention(
                        entity=parent,
                        surface=m.surface,
                        start=m.start,
                        end=m.end,
                        section="inferred",
                        negated=m.negated,
                    )
                )
                self.stats.inferred_from_ontology += 1
        return out

    def _curated(self, evidence: Evidence) -> list[EntityMention]:
        """Europe PMC MeSH / chemical annotations. Live mode only - see module docstring."""
        out: list[EntityMention] = []
        for meta_key, kind, section in (
            ("mesh", EntityKind.DISEASE, "mesh"),
            ("chemicals", EntityKind.DRUG, "chemical"),
        ):
            for raw in evidence.meta.get(meta_key, []) or []:
                entity = self.lexicon.resolve(raw, kind)
                if entity is None:
                    continue
                out.append(
                    EntityMention(
                        entity=entity,
                        surface=raw,
                        start=-1,
                        end=-1,
                        section=section,
                        negated=False,
                    )
                )
                self.stats.from_curated_annotations += 1
        return out

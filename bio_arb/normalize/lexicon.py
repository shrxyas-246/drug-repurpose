"""Dictionary-based entity recognition over the reference vocabularies.

Design choices and why:

* **Longest match wins.** "multiple sclerosis" must not be shredded into
  "sclerosis"; "non-small cell lung carcinoma" must not become "carcinoma".
* **Non-overlapping.** One span, one entity, so counts cannot double-fire.
* **Case-sensitive for acronyms.** See ambiguity.requires_case_match.
* **No stemming beyond a light plural rule.** Aggressive stemming collides
  distinct diseases; the ontologies already carry the surface variants.
* **Ontology parents are kept** so the normaliser can roll evidence up one
  level. Papers write "pulmonary hypertension" where trials register "pulmonary
  arterial hypertension"; without roll-up the evidence for one signal is split
  across two ontology nodes and neither accumulates enough to pass a gate.

The index is a dict from a normalised n-gram string to candidate entries, which
makes matching linear in tokens x max_ngram and trivially inspectable.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config import REFERENCE
from ..models import EntityKind, EntityRef
from .ambiguity import MIN_DISEASE_DEPTH, is_blocked, requires_case_match

MAX_NGRAM = 7

_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9\-']*|\d+[A-Za-z]*")


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int


def tokenize(text: str) -> list[Token]:
    return [Token(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(text)]


def normalise_key(s: str) -> str:
    """Key used for index lookup: casefolded, hyphens and spacing flattened."""
    s = s.lower().replace("-", " ").replace("'", "")
    return re.sub(r"\s+", " ", s).strip()


def depluralise(key: str) -> str:
    """Light plural handling on the final token only.

    The -oses rule matters more than it looks: MONDO is full of terms whose
    plural is Greek, and "diagnoses"/"fibroses"/"stenoses" have to reach
    "diagnosis"/"fibrosis"/"stenosis" or the match is simply missed.
    """
    if key.endswith("ies") and len(key) > 4:
        return key[:-3] + "y"
    if key.endswith("oses") and len(key) > 5:
        return key[:-4] + "osis"
    if key.endswith("s") and not key.endswith("ss") and len(key) > 3:
        return key[:-1]
    return key


def _depth_index(entries: list[dict]) -> dict[str, int]:
    """Shortest is_a distance from the ontology root, per term.

    Depth is the honest measure of how general a term is: no string rule can
    tell "inflammatory disease" from "Parkinson disease", but the hierarchy
    can. Cycles are guarded, because ontologies occasionally contain them.
    """
    parents = {e["id"]: e.get("parents", []) for e in entries}
    depth: dict[str, int] = {}

    def resolve(node: str, stack: frozenset) -> int:
        if node in depth:
            return depth[node]
        if node in stack or node not in parents or not parents[node]:
            return 0
        value = 1 + min(resolve(p, stack | {node}) for p in parents[node])
        depth[node] = value
        return value

    for eid in parents:
        depth[eid] = resolve(eid, frozenset())
    return depth


@dataclass
class LexEntry:
    entity: EntityRef
    surface: str                 # the surface form as written in the vocabulary
    case_sensitive: bool


@dataclass
class Match:
    entity: EntityRef
    surface: str
    start: int
    end: int


@dataclass
class Lexicon:
    """Merged drug / disease / gene dictionary with an n-gram index."""

    index: dict[str, list[LexEntry]] = field(default_factory=dict)
    max_ngram: int = MAX_NGRAM
    stats: dict[str, int] = field(default_factory=dict)
    by_id: dict[str, EntityRef] = field(default_factory=dict)
    parents: dict[str, list[str]] = field(default_factory=dict)
    _children: dict[str, list[str]] | None = None

    # -- construction -------------------------------------------------------

    MIN_GENE_ALIAS_LEN = 4

    def add(self, entity: EntityRef, surface: str, is_canonical: bool = True) -> None:
        surface = surface.strip()
        if not surface or is_blocked(entity.kind.value, surface):
            return
        # Gene *aliases* are the worst offenders in HGNC: PDE is an alias of
        # ALDH7A1, SC of ERMAP, B of PPIB. Approved symbols of three letters
        # (TNF, IL6, ACE) are real and kept; short aliases are not worth it.
        if (
            entity.kind is EntityKind.GENE
            and not is_canonical
            and len(surface) < self.MIN_GENE_ALIAS_LEN
        ):
            return
        key = normalise_key(surface)
        if not key or len(key.split()) > self.max_ngram:
            return
        entry = LexEntry(entity, surface, requires_case_match(surface))
        bucket = self.index.setdefault(key, [])
        if not any(e.entity.id == entity.id and e.surface == surface for e in bucket):
            bucket.append(entry)

    @classmethod
    def load(
        cls,
        kinds: tuple[str, ...] = ("drugs", "diseases", "genes"),
        directory: Path | None = None,
    ) -> "Lexicon":
        directory = directory or REFERENCE
        lex = cls()
        kind_map = {
            "drugs": EntityKind.DRUG,
            "diseases": EntityKind.DISEASE,
            "genes": EntityKind.GENE,
        }
        for name in kinds:
            path = directory / f"{name}.json"
            if not path.exists():
                raise FileNotFoundError(
                    f"Missing reference vocabulary {path}. "
                    f"Run: python scripts/build_reference.py"
                )
            payload = json.loads(path.read_text(encoding="utf-8"))
            kind = kind_map[name]
            count = 0
            skipped = 0
            shallow = 0
            depth_of = (
                _depth_index(payload["entries"]) if kind is EntityKind.DISEASE else {}
            )
            for e in payload["entries"]:
                # If the canonical name itself is too generic, the whole concept
                # goes - otherwise MONDO:0000001 ("disease") re-enters through
                # its synonym "condition" and matches ordinary prose.
                if is_blocked(kind.value, e["name"]):
                    skipped += 1
                    continue
                if (
                    kind is EntityKind.DISEASE
                    and depth_of.get(e["id"], 99) < MIN_DISEASE_DEPTH
                ):
                    shallow += 1
                    continue
                ref = EntityRef(id=e["id"], kind=kind, name=e["name"])
                lex.by_id[ref.id] = ref
                if e.get("parents"):
                    lex.parents[ref.id] = list(e["parents"])
                lex.add(ref, e["name"], is_canonical=True)
                for syn in e.get("synonyms", []):
                    lex.add(ref, syn, is_canonical=False)
                count += 1
            lex.stats[f"{name}_skipped_generic"] = skipped
            if kind is EntityKind.DISEASE:
                lex.stats["diseases_skipped_shallow"] = shallow
            lex.stats[name] = count
        lex.stats["index_keys"] = len(lex.index)
        return lex

    # -- matching -----------------------------------------------------------

    def match(self, text: str) -> list[Match]:
        """Longest-match-first, non-overlapping dictionary scan."""
        tokens = tokenize(text)
        matches: list[Match] = []
        i = 0
        n = len(tokens)
        while i < n:
            best: Match | None = None
            best_len = 0
            upper = min(self.max_ngram, n - i)
            for span in range(upper, 0, -1):
                if best is not None:
                    break
                window = tokens[i : i + span]
                surface = text[window[0].start : window[-1].end]
                for key in self._keys_for(surface):
                    for entry in self.index.get(key, ()):
                        if entry.case_sensitive and entry.surface != surface:
                            continue
                        best = Match(entry.entity, surface, window[0].start, window[-1].end)
                        best_len = span
                        break
                    if best is not None:
                        break
            if best is not None:
                matches.append(best)
                i += best_len
            else:
                i += 1
        return matches

    @staticmethod
    def _keys_for(surface: str) -> tuple[str, ...]:
        key = normalise_key(surface)
        plural = depluralise(key)
        return (key,) if plural == key else (key, plural)

    def parents_of(self, entity: EntityRef) -> list[EntityRef]:
        """Immediate superclasses that survived the generic-term filter.

        Generic ancestors were dropped at load time and are absent from `by_id`,
        so roll-up cannot climb into "disease" or "disorder".
        """
        out = []
        for pid in self.parents.get(entity.id, ()):
            parent = self.by_id.get(pid)
            if parent is not None:
                out.append(parent)
        return out

    def children_of(self, entity: EntityRef) -> list[EntityRef]:
        """Immediate subclasses, from an inverted view of the parent map.

        Built once on first use: the reference layer needs it to notice that an
        approval recorded against a narrow subtype also settles the broader
        term a rolled-up candidate sits on.
        """
        if self._children is None:
            inverted: dict[str, list[str]] = {}
            for child, parents in self.parents.items():
                for parent in parents:
                    inverted.setdefault(parent, []).append(child)
            self._children = inverted
        return [
            self.by_id[cid]
            for cid in self._children.get(entity.id, ())
            if cid in self.by_id
        ]

    def resolve(
        self,
        surface: str,
        kind: EntityKind | None = None,
        case_insensitive: bool = False,
    ) -> EntityRef | None:
        """Resolve a whole string (e.g. a trial intervention field) to one entity.

        `case_insensitive` is for looking up *curated reference data*, where the
        caller already knows it means the disease: a hand-written table row
        saying "covid-19" should find COVID-19, even though the same relaxation
        applied to free text would match every stray acronym. Never pass it when
        scanning prose.
        """
        for key in self._keys_for(surface):
            for entry in self.index.get(key, ()):
                if kind is not None and entry.entity.kind is not kind:
                    continue
                if (
                    not case_insensitive
                    and entry.case_sensitive
                    and entry.surface != surface.strip()
                ):
                    continue
                return entry.entity
        return None

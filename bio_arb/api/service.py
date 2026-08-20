"""Service state: the wiring the API handlers are not allowed to contain.

Holds the loaded lexicon, the store, and the live corpus from the most recent
scan, so that demo injection can run new evidence through the same pipeline
instance rather than a parallel code path.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..config import SETTINGS
from ..events import BUS, EventType
from ..ingest.base import HttpClient, TopicQuery
from ..ingest.europepmc import EuropePmcAdapter
from ..ingest.pair_focus import PairFocusedSweep
from ..ingest.sweep import default_adapters, sweep
from ..models import Evidence, SourceType
from ..noise.enrichment import EuropePmcBackground
from ..noise.known import (
    FdaLabelIndications,
    KnownFilter,
    ReferenceIndications,
    TrialDerivedKnown,
    UndatedPolicy,
)
from ..normalize.lexicon import Lexicon
from ..normalize.normalizer import Normalizer
from ..pipeline import Pipeline
from ..storage.db import Store


class ServiceState:
    def __init__(self) -> None:
        self.lexicon: Lexicon | None = None
        self.store: Store | None = None
        self.client: HttpClient | None = None
        self.corpus: list[Evidence] = []
        self.watchlist: list[str] = []
        self.last_run_id: str = ""

    # -- lifecycle ----------------------------------------------------------

    def open(self) -> None:
        self.store = Store()
        self.client = HttpClient()
        try:
            self.lexicon = Lexicon.load()
        except FileNotFoundError:
            # the API still serves persisted results without the vocabularies;
            # only scanning and injection need them
            self.lexicon = None

    def close(self) -> None:
        if self.store is not None:
            self.store.close()
        if self.client is not None:
            self.client.close()

    def has_corpus(self) -> bool:
        return bool(self.corpus)

    # -- operations ---------------------------------------------------------

    def _require_lexicon(self) -> Lexicon:
        if self.lexicon is None:
            raise RuntimeError(
                "reference vocabularies missing - run scripts/build_reference.py"
            )
        return self.lexicon

    def run_scan(self, drugs: list[str], limit: int = 150, focus_pairs: int = 20) -> dict:
        lexicon = self._require_lexicon()
        assert self.client is not None and self.store is not None

        topics = [TopicQuery([d], d) for d in drugs]
        evidence, report = sweep(
            default_adapters(self.client, live=True),
            topics,
            as_of=None,
            limit_per_source=limit,
            client=self.client,
        )
        BUS.emit(
            EventType.EVIDENCE_INGESTED,
            documents=len(evidence),
            per_source=report.per_source,
            watchlist=drugs,
        )

        normalizer = Normalizer(lexicon, use_curated_annotations=True)
        normalizer.annotate_all(evidence)

        known = KnownFilter(
            providers=[
                ReferenceIndications(
                    lexicon=lexicon, undated_policy=UndatedPolicy.SUPPRESS_ALL
                ),
                TrialDerivedKnown(evidence),
                FdaLabelIndications(self.client, lexicon),
            ]
        )
        pipeline = Pipeline(normalizer, known, settings=SETTINGS, bus=BUS)
        background = EuropePmcBackground(
            EuropePmcAdapter(self.client, SourceType.LITERATURE), as_of=None
        )
        result = pipeline.run(
            evidence,
            background=background,
            already_normalized=True,
            focus=PairFocusedSweep(self.client),
            max_focus_pairs=focus_pairs,
        )

        self.corpus = evidence
        self.watchlist = drugs
        self.pipeline = pipeline
        self.background = background
        self.last_run_id = self.store.save_run(result, evidence)

        return {
            "run_id": self.last_run_id,
            "funnel": result.funnel.to_json(),
            "surfaced": [s.to_json() for s in result.signals[:25]],
            "notes": result.notes,
        }

    def inject(
        self, title: str, abstract: str, source_type: str = "demo", source_id: str = ""
    ) -> dict[str, Any]:
        """Push one record through normalisation + the real pipeline."""
        lexicon = self._require_lexicon()
        assert self.store is not None

        try:
            st = SourceType(source_type)
        except ValueError:
            st = SourceType.DEMO
        if st is not SourceType.DEMO and not source_id:
            # a non-demo record must carry a real external id, or it is fabricated
            st = SourceType.DEMO

        evidence = Evidence(
            source_type=st,
            source_id=source_id or f"demo:{abs(hash(title)) % 10**10}",
            title=title,
            abstract=abstract,
            published_at=datetime.now(timezone.utc),
            venue="demo injection",
            meta={"injected": True},
        )

        normalizer = Normalizer(lexicon, use_curated_annotations=False)
        normalizer.annotate(evidence)
        BUS.emit(
            EventType.EVIDENCE_INGESTED,
            documents=1,
            per_source={st.value: 1},
            injected=True,
            title=title,
        )

        before = {
            s["signal_id"]: s["score"]
            for s in self.store.signals(status="surfaced", limit=500)[0]
        }

        self.corpus = [e for e in self.corpus if e.evidence_id != evidence.evidence_id]
        self.corpus.append(evidence)
        self.corpus.sort(key=lambda e: e.published_at)

        known = KnownFilter(
            providers=[
                ReferenceIndications(
                    lexicon=lexicon, undated_policy=UndatedPolicy.SUPPRESS_ALL
                ),
                TrialDerivedKnown(self.corpus),
            ]
        )
        pipeline = Pipeline(normalizer, known, settings=SETTINGS, bus=BUS)
        result = pipeline.run(
            self.corpus,
            background=getattr(self, "background", None),
            already_normalized=True,
            focus=None,                 # injection re-scores; it does not re-crawl
        )
        self.last_run_id = self.store.save_run(result, self.corpus)

        changed = []
        for s in result.signals:
            prev = before.get(s.signal_id)
            if prev is None or abs(prev - s.score) > 0.01:
                changed.append(
                    {
                        "signal_id": s.signal_id,
                        "pair": f"{s.drug.name} -> {s.disease.name}",
                        "previous_score": prev,
                        "score": round(s.score, 2),
                        "is_new": prev is None,
                    }
                )

        return {
            "evidence_id": evidence.evidence_id,
            "source_type": st.value,
            "counts_toward_diversity_gate": st.is_real,
            "entities": evidence.to_json()["entities"],
            "run_id": self.last_run_id,
            "funnel": result.funnel.to_json(),
            "changed_signals": changed[:25],
        }

"""Central, inspectable configuration.

Every threshold and weight that affects a score lives here so that a run can be
reproduced and so the backtest can sweep them. Nothing else may hard-code a
threshold.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
REFERENCE = DATA / "reference"
CACHE = DATA / "cache"
REPORTS = ROOT / "reports"

for _p in (DATA, REFERENCE, CACHE, REPORTS):
    _p.mkdir(parents=True, exist_ok=True)


@dataclass
class ScoreWeights:
    """Weights for the triage score. Sum of positive weights is normalised to 1."""

    novelty: float = 0.22
    biological_relevance: float = 0.20
    evidence_diversity: float = 0.20
    recency_velocity: float = 0.20
    clinical_momentum: float = 0.18
    contradiction: float = 0.25    # penalty multiplier, applied after the sum

    def positive_sum(self) -> float:
        return (
            self.novelty
            + self.biological_relevance
            + self.evidence_diversity
            + self.recency_velocity
            + self.clinical_momentum
        )


@dataclass
class Settings:
    # ---- noise reduction -------------------------------------------------
    min_enrichment_ratio: float = 2.0     # observed / expected must exceed this
    max_enrichment_p: float = 0.05        # hypergeometric survival p
    use_fdr: bool = True                  # Benjamini-Hochberg on the p-values
    max_enrichment_q: float = 0.10
    min_cooccurrence: int = 2             # a single co-mention is never a signal
    min_source_types: int = 2             # HARD diversity gate (brief s5.4)
    known_filter_enabled: bool = True
    # A guard against a runaway corpus, not a routine trim. At 250 the first
    # backtest silently dropped the target pair from testing at two cutoffs,
    # which is the worst kind of miss: one with no reason attached. Counts
    # are prefetched concurrently, so a high cap is affordable.
    max_enrichment_tests: int = 1500

    # ---- scoring ---------------------------------------------------------
    weights: ScoreWeights = field(default_factory=ScoreWeights)
    surface_threshold: float = 55.0       # score >= this may surface
    decay_half_life_days: float = 365.0   # exponential recency decay
    velocity_window_days: int = 365       # recent window for growth ratio

    # ---- ingestion -------------------------------------------------------
    http_timeout: float = 30.0
    http_cache_enabled: bool = True
    max_records_per_source: int = 400
    user_agent: str = (
        "biotech-arbitrage-engine/0.1 (research prototype; contact: repo owner)"
    )

    # ---- storage ---------------------------------------------------------
    db_path: str = str(DATA / "state.db")

    @property
    def decay_lambda(self) -> float:
        """lambda for weight(age) = exp(-lambda * age_days)."""
        import math

        return math.log(2.0) / self.decay_half_life_days

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def load(cls, path: str | os.PathLike | None = None) -> "Settings":
        """Load overrides from JSON; unspecified keys keep their defaults."""
        if path is None:
            path = os.environ.get("BIOARB_CONFIG", "")
        if not path or not Path(path).exists():
            return cls()
        raw = json.loads(Path(path).read_text())
        weights = ScoreWeights(**raw.pop("weights", {}))
        return cls(weights=weights, **raw)


SETTINGS = Settings.load()

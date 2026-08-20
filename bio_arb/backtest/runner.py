"""Run the detector against frozen historical evidence and report honestly.

Protocol (build brief s9):
  1. take a documented historical repurposing case;
  2. reconstruct its evidence timeline from live sources;
  3. freeze information at a series of historical cutoff dates;
  4. run the *same* detector using only evidence available by each date;
  5. record when the target pair crosses the surfacing threshold;
  6. compare that to the date the relationship was publicly recognised;
  7. report misses and false positives;
  8. report the evaluation denominator.

What "false positive" means here, stated precisely, because a vague definition
would flatter the result: at a given cutoff it is any *other* pair that surfaced
alongside (or instead of) the target. Some of those will be real signals we have
no ground truth for - they are counted as false positives anyway, which makes
this the pessimistic reading rather than the flattering one.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime

from ..config import REPORTS, SETTINGS, Settings
from ..events import EventBus
from ..ingest.base import HttpClient, TopicQuery
from ..ingest.europepmc import EuropePmcAdapter
from ..ingest.pair_focus import PairFocusedSweep
from ..ingest.sweep import default_adapters, sweep
from ..models import EntityKind, SignalStatus, SourceType
from ..noise.enrichment import EuropePmcBackground, LocalCorpusBackground
from ..noise.known import (
    KnownFilter,
    ReferenceIndications,
    TrialDerivedKnown,
    UndatedPolicy,
)
from ..storage.reference_db import IndicationReferenceStore
from ..normalize.lexicon import Lexicon
from ..normalize.normalizer import Normalizer
from ..pipeline import Pipeline
from .cases import CASES, CONTROL_DRUGS, CaseOutcome, HistoricalCase


def _rank_of_target(gate_passing: list[dict]) -> int | None:
    """1-based rank of the target among pairs that cleared every hard gate.

    Independent of the surfacing threshold, so it measures the detector rather
    than the cut-off chosen for the demo.
    """
    ordered = sorted(gate_passing, key=lambda r: -r["score"])
    for i, row in enumerate(ordered, 1):
        if row["is_target"]:
            return i
    return None


@dataclass
class BacktestConfig:
    limit_per_source: int = 300
    include_controls: bool = True
    global_background: bool = True     # Europe PMC counts rather than local ones
    focused_pass: bool = True          # refetch real evidence per candidate pair
    max_focus_pairs: int = 30
    per_pair_limit: int = 60
    # How the reference layer treats assertions with no indication-level
    # date. dated_only is the sole leak-free choice and therefore the
    # default; see bio_arb/noise/known.py.
    undated_policy: str = "dated_only"
    settings: Settings = field(default_factory=lambda: SETTINGS)


class Backtester:
    def __init__(
        self,
        lexicon: Lexicon,
        client: HttpClient | None = None,
        config: BacktestConfig | None = None,
    ) -> None:
        self.lexicon = lexicon
        self.client = client or HttpClient()
        self.config = config or BacktestConfig()
        # curated annotations are OFF: MeSH terms are assigned and revised after
        # publication, which would leak later knowledge past the cutoff
        self.normalizer = Normalizer(lexicon, use_curated_annotations=False)
        # The reference index is loaded once and shared by every cutoff, so all
        # cutoffs are judged against one immutable snapshot of the reference.
        store = IndicationReferenceStore()
        self.reference_index = store.load_all()
        self.reference_stats = store.stats()
        store.close()

    # ------------------------------------------------------------------ run --

    def run_case(self, case: HistoricalCase, verbose: bool = True) -> CaseOutcome:
        outcome = CaseOutcome(case=case)

        drug = self.lexicon.resolve(case.drug_name, EntityKind.DRUG)
        disease = self._resolve_disease(case)
        if drug is None or disease is None:
            outcome.resolution_error = (
                f"could not resolve {'drug ' + case.drug_name if drug is None else ''}"
                f"{' and ' if drug is None and disease is None else ''}"
                f"{'disease ' + case.disease_name if disease is None else ''}"
                " in the reference vocabularies"
            )
            return outcome

        topics = [TopicQuery(case.drug_terms, case.key)]
        if self.config.include_controls:
            topics += [TopicQuery(terms, terms[0]) for terms in CONTROL_DRUGS]

        for cutoff in case.cutoffs:
            row = self._run_cutoff(case, topics, cutoff, drug.id, disease.id)
            outcome.per_cutoff.append(row)
            if verbose:
                print(
                    f"  {cutoff.date()}  corpus={row['evidence']:>4} "
                    f"pairs={row['funnel']['pairs_evaluated']:>4} "
                    f"surfaced={row['funnel']['surfaced']:>3} "
                    f"target={row['target_status']}"
                    + (f" rank={row['target_rank']}" if row["target_rank"] else "")
                )
            if row["target_status"] == SignalStatus.SURFACED.value and not outcome.recovered:
                outcome.recovered = True
                outcome.first_surfaced_at = cutoff
                outcome.first_surfaced_rank = row["target_rank"]
                outcome.days_before_recognition = (case.recognition_date - cutoff).days

        return outcome

    def _run_cutoff(
        self,
        case: HistoricalCase,
        topics: list[TopicQuery],
        cutoff: datetime,
        drug_id: str,
        disease_id: str,
    ) -> dict:
        adapters = default_adapters(self.client, live=False)
        evidence, ingest_report = sweep(
            adapters,
            topics,
            as_of=cutoff,
            limit_per_source=self.config.limit_per_source,
            client=self.client,
        )

        # A fresh bus per cutoff: events from one frozen run must not leak into
        # another, and the live UI stream is a separate concern entirely.
        bus = EventBus()

        self.normalizer = Normalizer(self.lexicon, use_curated_annotations=False)
        self.normalizer.annotate_all(evidence)

        known = KnownFilter(
            providers=[
                ReferenceIndications(
                    index=self.reference_index,
                    lexicon=self.lexicon,
                    undated_policy=UndatedPolicy(self.config.undated_policy),
                ),
                TrialDerivedKnown(evidence),
            ]
        )
        pipeline = Pipeline(
            self.normalizer, known, settings=self.config.settings, bus=bus
        )

        background = None
        if self.config.global_background:
            background = EuropePmcBackground(
                EuropePmcAdapter(self.client, SourceType.LITERATURE), as_of=cutoff
            )

        focus = (
            PairFocusedSweep(self.client, per_pair_limit=self.config.per_pair_limit)
            if self.config.focused_pass
            else None
        )
        result = pipeline.run(
            evidence,
            as_of=cutoff,
            background=background,
            already_normalized=True,
            focus=focus,
            max_focus_pairs=self.config.max_focus_pairs,
        )

        target = result.by_pair(drug_id, disease_id)
        rank = result.rank_of(target) if target else None

        # Scores of every pair that cleared the hard gates (known-relationship,
        # diversity, enrichment) and so is separated from the rest by the score
        # threshold alone. Recording them lets the report show how recovery and
        # false positives trade off across thresholds, instead of quietly
        # picking the threshold that makes the demo work.
        gate_passing = [
            {"pair": f"{sig.drug.name} -> {sig.disease.name}",
             "score": round(sig.score, 2),
             "is_target": sig.pair_id == f"{drug_id}|{disease_id}"}
            for sig in result.all_signals
            if sig.status in (SignalStatus.SURFACED, SignalStatus.SUPPRESSED_SCORE)
        ]

        # false positives = everything else that surfaced at this cutoff
        others = [s for s in result.signals if s.pair_id != f"{drug_id}|{disease_id}"]

        return {
            "cutoff": cutoff.date().isoformat(),
            "evidence": len(evidence),
            "ingest": ingest_report.per_source,
            "ingest_errors": ingest_report.errors[:5],
            "funnel": result.funnel.to_json(),
            "target_status": target.status.value if target else "not_generated",
            "target_score": round(target.score, 2) if target else None,
            "target_rank": rank,
            "target_suppression_reason": target.suppression_reason if target else "",
            "target_enrichment": (
                target.enrichment.to_json() if target and target.enrichment else None
            ),
            "target_evidence_count": len(target.evidence_ids) if target else 0,
            "false_positives": len(others),
            "top_other_signals": [
                {"pair": f"{s.drug.name} -> {s.disease.name}", "score": round(s.score, 2)}
                for s in others[:5]
            ],
            "known_provider_counts": result.known_provider_counts,
            "suppression_metrics": result.suppression_metrics,
            "gate_passing": sorted(gate_passing, key=lambda r: -r["score"]),
            "target_rank_of_eligible": _rank_of_target(gate_passing),
            "eligible_pairs": len(gate_passing),
            "notes": result.notes,
        }

    def _resolve_disease(self, case: HistoricalCase):
        for name in [case.disease_name, *case.disease_aliases]:
            found = self.lexicon.resolve(name, EntityKind.DISEASE)
            if found is not None:
                return found
        return None

    # --------------------------------------------------------------- report --

    def run_all(self, keys: list[str] | None = None, verbose: bool = True) -> dict:
        keys = keys or list(CASES)
        outcomes = []
        for key in keys:
            case = CASES[key]
            if verbose:
                print(f"\n[{key}] {case.label}  (recognised {case.recognition_date.date()})")
            outcomes.append(self.run_case(case, verbose=verbose))
        return self.summarise(outcomes)

    def summarise(self, outcomes: list[CaseOutcome]) -> dict:
        recovered = [o for o in outcomes if o.recovered]
        leads = [o.days_before_recognition for o in recovered if o.days_before_recognition]
        total_pairs = sum(
            row["funnel"]["pairs_evaluated"] for o in outcomes for row in o.per_cutoff
        )
        total_surfaced = sum(
            row["funnel"]["surfaced"] for o in outcomes for row in o.per_cutoff
        )
        total_fp = sum(row["false_positives"] for o in outcomes for row in o.per_cutoff)

        best_ranks = {}
        for outcome in outcomes:
            ranked = [
                (row["cutoff"], row.get("target_rank_of_eligible"), row.get("eligible_pairs"))
                for row in outcome.per_cutoff
                if row.get("target_rank_of_eligible")
            ]
            if ranked:
                cutoff, rank, eligible = min(ranked, key=lambda r: r[1])
                best_ranks[outcome.case.key] = {
                    "best_rank": rank,
                    "of_eligible_pairs": eligible,
                    "at_cutoff": cutoff,
                }

        payload = {
            "generated_at": datetime.now().astimezone().isoformat(),
            "reference": {
                **self.reference_stats,
                "undated_policy": self.config.undated_policy,
            },
            "target_rank_among_eligible": best_ranks,
            "threshold_sensitivity": self.threshold_sensitivity(outcomes),
            "settings": self.config.settings.to_json(),
            "denominator": {
                "cases": len(outcomes),
                "cutoff_runs": sum(len(o.per_cutoff) for o in outcomes),
                "candidate_pairs_evaluated_total": total_pairs,
                "signals_surfaced_total": total_surfaced,
                "non_target_surfaced_total": total_fp,
            },
            "recovery": {
                "recovered": len(recovered),
                "missed": len(outcomes) - len(recovered),
                "median_days_before_recognition": (
                    sorted(leads)[len(leads) // 2] if leads else None
                ),
            },
            "cases": [o.to_json() for o in outcomes],
        }
        return payload

    @staticmethod
    def threshold_sensitivity(
        outcomes: list[CaseOutcome],
        thresholds: tuple[float, ...] = (10, 20, 30, 35, 40, 45, 50, 55, 60, 70, 80),
    ) -> list[dict]:
        """How recovery and false positives trade off against the threshold.

        The surfacing threshold is the one parameter with no principled value,
        so instead of asserting one, the report shows the whole curve. Note the
        obvious caveat, which belongs next to the numbers: choosing a threshold
        by reading this table is fitting to a handful of cases, and the result
        is a design decision, not a validated operating point.
        """
        rows = []
        for t in thresholds:
            recovered = 0
            non_target = 0
            for outcome in outcomes:
                hit = False
                for cutoff_row in outcome.per_cutoff:
                    for entry in cutoff_row.get("gate_passing", []):
                        if entry["score"] < t:
                            continue
                        if entry["is_target"]:
                            hit = True
                        else:
                            non_target += 1
                recovered += int(hit)
            rows.append(
                {
                    "threshold": t,
                    "cases_recovered": recovered,
                    "cases_total": len(outcomes),
                    "non_target_signals": non_target,
                }
            )
        return rows

    @staticmethod
    def write_report(payload: dict, name: str = "backtest") -> str:
        path = REPORTS / f"{name}.json"
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return str(path)


def render_summary(payload: dict) -> str:
    d = payload["denominator"]
    r = payload["recovery"]
    lines = [
        "=" * 72,
        "BACKTEST SUMMARY",
        "=" * 72,
        f"cases run                        : {d['cases']}",
        f"frozen cutoff runs               : {d['cutoff_runs']}",
        f"candidate pairs evaluated (total): {d['candidate_pairs_evaluated_total']}",
        f"signals surfaced (total)         : {d['signals_surfaced_total']}",
        f"non-target surfaced (total)      : {d['non_target_surfaced_total']}",
        f"cases recovered                  : {r['recovered']} / {d['cases']}",
        f"cases missed                     : {r['missed']}",
        f"median lead time (days)          : {r['median_days_before_recognition']}",
        "",
    ]
    ranks = payload.get("target_rank_among_eligible", {})
    if ranks:
        lines.append("target rank among pairs clearing every hard gate")
        lines.append("  (threshold-free: measures the detector, not the cut-off)")
        for key, row in ranks.items():
            lines.append(
                f"    {key}: best rank {row['best_rank']} of "
                f"{row['of_eligible_pairs']} eligible, at cutoff {row['at_cutoff']}"
            )
        lines.append("")

    ref = payload.get("reference", {})
    if ref:
        lines.append("known-relationship reference")
        lines.append(
            f"    {ref.get('total_rows', 0)} relationships, "
            f"{ref.get('distinct_drugs', 0)} drugs x {ref.get('distinct_diseases', 0)} diseases, "
            f"backend {ref.get('backend')}"
        )
        for source, row in (ref.get("per_source") or {}).items():
            lines.append(f"      {source:14s} {row['rows']:>7} rows, {row['dated']} dated")
        lines.append(f"    undated policy: {ref.get('undated_policy')}")
        lines.append("")

    totals = {}
    for case in payload["cases"]:
        for row in case["per_cutoff"]:
            for key, value in (row.get("suppression_metrics") or {}).items():
                if isinstance(value, int):
                    totals[key] = totals.get(key, 0) + value
    if totals:
        lines.append("suppression accounting (all cutoffs)")
        for key in (
            "candidates_evaluated", "known_relationships_suppressed",
            "diversity_gate_failures", "enrichment_failures",
            "threshold_failures", "surfaced_signals",
        ):
            if key in totals:
                lines.append(f"    {key:34s} {totals[key]}")
        lines.append("")

    lines.append("threshold sensitivity (recovery vs non-target volume)")
    lines.append(f"  {'thresh':>7}  {'recovered':>10}  {'non-target signals':>19}")
    for row in payload.get("threshold_sensitivity", []):
        lines.append(
            f"  {row['threshold']:>7}  "
            f"{str(row['cases_recovered']) + '/' + str(row['cases_total']):>10}  "
            f"{row['non_target_signals']:>19}"
        )
    lines.append("")
    lines.append(
        "  NOTE: picking a threshold from this table is fitting to a handful of"
    )
    lines.append(
        "  cases. It is a design decision, not a validated operating point."
    )
    lines.append("")

    for case in payload["cases"]:
        lines.append(f"--- {case['label']}")
        if case["resolution_error"]:
            lines.append(f"    SKIPPED: {case['resolution_error']}")
            continue
        if case["recovered"]:
            lines.append(
                f"    recovered {case['first_surfaced_at']}, "
                f"{case['days_before_recognition']} days before recognition "
                f"({case['recognition_date']}), rank {case['first_surfaced_rank']}"
            )
        else:
            lines.append(f"    MISSED (recognised {case['recognition_date']})")
            last = case["per_cutoff"][-1] if case["per_cutoff"] else None
            if last:
                lines.append(
                    f"    final cutoff {last['cutoff']}: target {last['target_status']}"
                    f" :: {last['target_suppression_reason'] or 'no reason recorded'}"
                )
    return "\n".join(lines)

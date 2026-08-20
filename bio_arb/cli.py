"""Command line entry point.

    python -m bio_arb.cli scan --drug metformin --drug pioglitazone
    python -m bio_arb.cli backtest --case sildenafil_pah
    python -m bio_arb.cli serve
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone

from .backtest.cases import CASES
from .backtest.runner import BacktestConfig, Backtester, render_summary
from .config import REPORTS, SETTINGS
from .ingest.base import HttpClient, TopicQuery
from .ingest.europepmc import EuropePmcAdapter
from .ingest.pair_focus import PairFocusedSweep
from .ingest.sweep import default_adapters, sweep
from .models import SourceType
from .noise.enrichment import EuropePmcBackground
from .noise.known import (
    FdaLabelIndications,
    KnownFilter,
    ReferenceIndications,
    TrialDerivedKnown,
    UndatedPolicy,
)
from .normalize.lexicon import Lexicon
from .normalize.normalizer import Normalizer
from .pipeline import Pipeline
from .storage.db import Store


def _parse_date(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)


def cmd_scan(args: argparse.Namespace) -> None:
    lexicon = Lexicon.load()
    print(f"lexicon: {lexicon.stats}")
    client = HttpClient()
    as_of = _parse_date(args.as_of)

    topics = [TopicQuery([d], d) for d in args.drug]
    adapters = default_adapters(client, live=as_of is None)
    evidence, report = sweep(
        adapters, topics, as_of=as_of, limit_per_source=args.limit, client=client
    )
    print(f"ingested {len(evidence)} documents :: {report.per_source}")
    for err in report.errors[:5]:
        print(f"  ingest error: {err}")

    normalizer = Normalizer(lexicon, use_curated_annotations=as_of is None)
    normalizer.annotate_all(evidence)

    # Live runs ask "is this known now", so an undated reference assertion is
    # exactly on point. A frozen run must not inherit that, hence dated_only.
    providers = [
        ReferenceIndications(
            lexicon=lexicon,
            undated_policy=(
                UndatedPolicy.SUPPRESS_ALL if as_of is None else UndatedPolicy.DATED_ONLY
            ),
        ),
        TrialDerivedKnown(evidence),
    ]
    if as_of is None:
        providers.append(FdaLabelIndications(client, lexicon))
    known = KnownFilter(providers=providers)

    background = None
    if args.global_background:
        background = EuropePmcBackground(
            EuropePmcAdapter(client, SourceType.LITERATURE), as_of=as_of
        )

    pipeline = Pipeline(normalizer, known, settings=SETTINGS)
    focus = None if args.no_focus else PairFocusedSweep(client)
    result = pipeline.run(
        evidence,
        as_of=as_of,
        background=background,
        already_normalized=True,
        focus=focus,
        max_focus_pairs=args.focus_pairs,
    )

    print("\n" + result.report())
    print(f"\nTop {min(args.top, len(result.signals))} surfaced signals:")
    for i, s in enumerate(result.signals[: args.top], 1):
        e = s.enrichment
        print(
            f"{i:>3}. {s.score:5.1f}  {s.drug.name} -> {s.disease.name}\n"
            f"      sources={[t.value for t in s.source_types]} "
            f"evidence={len(s.evidence_ids)} "
            f"enrichment={e.ratio:.1f}x p={e.p_value:.2g} q={e.q_value:.2g}"
            if e else
            f"{i:>3}. {s.score:5.1f}  {s.drug.name} -> {s.disease.name}"
        )

    if args.store:
        store = Store()
        store.save_run(result, evidence)
        print(f"\npersisted to {store.path}")


def cmd_backtest(args: argparse.Namespace) -> None:
    lexicon = Lexicon.load()
    tester = Backtester(
        lexicon,
        config=BacktestConfig(
            limit_per_source=args.limit,
            include_controls=not args.no_controls,
            global_background=not args.local_background,
            focused_pass=not args.no_focus,
            max_focus_pairs=args.focus_pairs,
            undated_policy=args.undated_policy,
        ),
    )
    payload = tester.run_all(keys=args.case or None)
    path = tester.write_report(payload, name=args.name)
    print("\n" + render_summary(payload))
    print(f"\nfull report written to {path}")


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("bio_arb.api.app:app", host=args.host, port=args.port, reload=False)


def cmd_cases(_: argparse.Namespace) -> None:
    for key, case in CASES.items():
        print(f"{key:24s} {case.label}")
        print(f"{'':24s} recognised {case.recognition_date.date()} - {case.recognition_basis}")
        print(f"{'':24s} {len(case.cutoffs)} cutoffs from {case.cutoffs[0].date()}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="bio_arb")
    sub = ap.add_subparsers(dest="command", required=True)

    s = sub.add_parser("scan", help="run the detector over live or frozen evidence")
    s.add_argument("--drug", action="append", required=True, help="repeatable watchlist drug")
    s.add_argument("--as-of", default=None, help="freeze at YYYY-MM-DD")
    s.add_argument("--limit", type=int, default=200)
    s.add_argument("--top", type=int, default=15)
    s.add_argument("--global-background", action="store_true",
                   help="use Europe PMC counts as the enrichment background")
    s.add_argument("--store", action="store_true", help="persist the run to SQLite")
    s.add_argument("--no-focus", action="store_true",
                   help="skip the focused per-pair refetch (faster, much weaker)")
    s.add_argument("--focus-pairs", type=int, default=30)
    s.set_defaults(func=cmd_scan)

    b = sub.add_parser("backtest", help="frozen historical validation")
    b.add_argument("--case", action="append", choices=list(CASES), default=None)
    b.add_argument("--limit", type=int, default=300)
    b.add_argument("--name", default="backtest")
    b.add_argument("--no-controls", action="store_true")
    b.add_argument("--local-background", action="store_true")
    b.add_argument("--no-focus", action="store_true")
    b.add_argument("--undated-policy", default="dated_only",
                   choices=[p.value for p in UndatedPolicy],
                   help="how the reference treats assertions with no date")
    b.add_argument("--focus-pairs", type=int, default=30)
    b.set_defaults(func=cmd_backtest)

    c = sub.add_parser("cases", help="list the historical cases")
    c.set_defaults(func=cmd_cases)

    v = sub.add_parser("serve", help="run the API")
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--port", type=int, default=8000)
    v.set_defaults(func=cmd_serve)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

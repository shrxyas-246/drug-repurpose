"""Scripted demo: a live scan, then an evidence injection, through the real pipeline.

Run the API first:

    python -m bio_arb.cli serve

then:

    python scripts/demo.py --drug baricitinib --drug colchicine

What the demo shows, and what it deliberately does not:

  * the funnel is printed before any signal is, so the denominator is on screen
    before the results are;
  * the injected record goes through normalisation, candidate generation, the
    gates and the scorer - the same code path as everything else;
  * the injection is flagged as demo evidence, so it cannot satisfy the
    two-source diversity gate on its own. It can move a pair that real evidence
    already supports. That is the honest version of a live demo, and the output
    says which signals moved and by how much.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def show_funnel(funnel: dict) -> None:
    print("\n  THE DENOMINATOR")
    order = [
        ("evidence_ingested", "documents ingested"),
        ("pairs_evaluated", "candidate pairs evaluated"),
        ("after_known_filter", "after known-relationship filter"),
        ("after_diversity_gate", "after 2-source-type gate"),
        ("after_enrichment", "after enrichment + FDR"),
        ("surfaced", "SURFACED"),
    ]
    for key, label in order:
        print(f"    {label:34s} {funnel.get(key, 0)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--drug", action="append", required=True)
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--limit", type=int, default=120)
    ap.add_argument("--title", default="")
    ap.add_argument("--abstract", default="")
    args = ap.parse_args()

    client = httpx.Client(base_url=args.api, timeout=900)

    health = client.get("/health").json()
    print(f"API up. database={health['database']}  lexicon={health['lexicon_loaded']}")

    print(f"\n[1/3] scanning watchlist: {', '.join(args.drug)}")
    scan = client.post(
        "/scan", json={"drugs": args.drug, "limit": args.limit, "focus_pairs": 20}
    ).json()
    show_funnel(scan["funnel"])

    print("\n  TOP SURFACED SIGNALS")
    if not scan["surfaced"]:
        print("    none cleared the threshold - that is a result, not a failure")
    for i, s in enumerate(scan["surfaced"][:8], 1):
        print(
            f"    {i}. {s['score']:5.1f}  {s['drug']} -> {s['disease']}"
            f"   [{', '.join(s['source_types'])}]  enrichment={s['enrichment']}x"
            f"  q={s['enrichment_q']:.2g}"
            if s.get("enrichment_q") is not None
            else f"    {i}. {s['score']:5.1f}  {s['drug']} -> {s['disease']}"
        )

    print("\n[2/3] injecting one evidence record through the real pipeline")
    title = args.title or (
        f"{args.drug[0]} attenuates inflammatory signalling in pulmonary fibrosis"
    )
    abstract = args.abstract or (
        f"In this study {args.drug[0]} reduced fibrotic remodelling and IL6 "
        f"expression in an experimental model of pulmonary fibrosis."
    )
    injected = client.post(
        "/demo/inject", json={"title": title, "abstract": abstract, "source_type": "demo"}
    ).json()

    print(f"    source type            : {injected['source_type']}")
    print(f"    counts toward gate     : {injected['counts_toward_diversity_gate']}")
    print(f"    entities recognised    : {json.dumps(injected['entities'])}")
    show_funnel(injected["funnel"])

    print("\n[3/3] signals that moved")
    if not injected["changed_signals"]:
        print("    none - the injected record did not change any ranking")
    for c in injected["changed_signals"][:10]:
        prev = "new" if c["is_new"] else f"{c['previous_score']:.1f}"
        print(f"    {c['pair']:52s} {prev:>6} -> {c['score']:.1f}")

    print("\nfeedback endpoint: POST /signals/<id>/feedback  {\"action\": \"confirm\"}")


if __name__ == "__main__":
    main()

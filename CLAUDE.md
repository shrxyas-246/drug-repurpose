# CLAUDE.md — Real-Time Biotech Arbitrage Engine

## What this is
A **scientific radar**, not a search engine or RAG chatbot. It answers:
"What changed recently around Drug X, and has that change created a new repurposing hypothesis?"

Differentiator = knowledge velocity + cross-source evidence convergence + **selectivity**.

## Non-negotiables
- Prove the detector before building elaborate infrastructure.
- **Never fabricate biomedical evidence.** Every Evidence record must trace to a real
  external id (PMID/PMCID/DOI/NCTID) or be explicitly flagged `source_type="demo"`.
- Normalize entities before scoring. No scoring on raw surface strings.
- Suppress known direct indications from the novel pool.
- Do not rely on raw co-occurrence. Use background-corrected enrichment.
- Do not claim statistical validity that has not been implemented.
- Scoring is deterministic and inspectable: same inputs -> same score, and every
  score carries the component breakdown that produced it.
- Keep ingestion / inference / storage / API concerns separable.
- Prefer a simple working component over an impressive but fragile one.
- The score is a **signal / triage score**, never a medical probability.

## Never demo without the denominator
Any result must be reportable as a funnel:
pairs evaluated -> known-filtered -> enrichment-filtered -> 2-source-gated -> surfaced.
Three cherry-picked successes with no denominator is the credibility hole this
project exists to avoid.

## Build order (proof order, not diagram order)
1. repo + schemas   2. ingestion   3. normalization   4. candidate generation
5. noise reduction  6. scoring     7. backtest        8. Go/event integration
9. frontend contract  10. demo injection

After each stage: run tests, run a real-data smoke test, report assumptions,
show changed files, and surface bad assumptions instead of silently redesigning.

## Layering rules
- `bio_arb/ingest/*` may not import scoring or storage internals; it yields `Evidence`.
- `bio_arb/normalize/*` is pure text -> normalized entities; no network at score time.
- `bio_arb/noise/*` and `bio_arb/scoring/*` are pure functions over stored state.
- `bio_arb/api/*` is transport only; no science in the handlers.
- Go (when added) owns events/API/concurrency only — Python owns all science.

## Time-freezing (backtest correctness)
Anything that touches the network must accept an `as_of` cutoff and must not return
information published after it. If a data source cannot honour `as_of`, it must
declare `supports_as_of = False` and be excluded from backtests.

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

## Runtime state vs. code defects
The database holds one row per *run*, and the API always serves `latest_run()`.
A run created with `--as-of <date>` is deliberately time-frozen and excludes
everything published after that cutoff. A stale historical run therefore looks
exactly like a broken data pipeline from the UI.

Before hunting a "data stops at <year>" bug, check what is actually stored:

```bash
python -c "import sqlite3;print(sqlite3.connect('data/state.db').execute('SELECT as_of,created_at FROM runs ORDER BY created_at DESC').fetchall())"
```

Live data comes from a scan with no cutoff (`POST /scan`, or
`bio_arb.cli scan` without `--as-of`). The UI must state a run's `as_of` when
it is historical - see `frontend/src/components/signals/RunBanner.tsx`.

## Query pipeline order
Search, filters and time range are applied **before** pagination, in SQL, by
`Store.signals()`. Both the page and its `total` come from one shared WHERE
builder (`Store._signal_query`) so they can never disagree. Never filter a page
that has already been sliced: the answer would depend on which page is open.

`/signals` must return `total`, not just `count`. Without a total a client
cannot know a second page exists, which is what made the app look capped at 50.

Filter options come from `GET /signals/facets`, derived from stored data, so the
UI cannot offer a filter the backend has no way to honour.

## Frontend conventions
- `frontend/src/components/signals/SignalExplorer.tsx` owns search, filters,
  time range and pagination. Keeping that state inside one subtree is why
  changing a page does not re-render the graph, event stream or source panel.
- `useSignalExplorer` guards races with a monotonic request id plus an
  `AbortController`; a slow page-1 response must never overwrite page 2.
- Loading states are distinct on purpose: `initial`, `filtering`, `paginating`,
  `realtime`. A realtime refresh keeps stale rows visible and dimmed; only an
  initial or filtering load shows skeletons.
- Colours are semantic tokens in `styles/themes.css` only. Two categories
  sharing a hex is a real bug: `--color-node-gene` and
  `--color-source-literature` were once identical.

## Commands
```bash
pytest -q                                   # backend, 108 tests
cd frontend && npm run typecheck && npm run build
python -m bio_arb.cli serve --port 8000     # API + WebSocket
cd frontend && npm run dev                  # UI on :5173
```
On Windows `pkill` does not reach these processes; stop a server by port with
`Get-NetTCPConnection -LocalPort <port> -State Listen` and `Stop-Process`.

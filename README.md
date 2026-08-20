# Real-Time Biotech Arbitrage Engine

A **scientific radar** for drug repurposing. It does not answer "what do we know
about Drug X?" - it answers *"what changed recently around Drug X, and has that
change created a new repurposing hypothesis?"*

The differentiator is not search. It is **selectivity**: the system is built to
throw candidates away, to say how many it threw away, and to be checked against
history.

---

## What actually works right now

Everything below runs against live public APIs. No fabricated evidence exists
anywhere in this repository.

| Stage | Status | Notes |
|---|---|---|
| Ingestion | working | Europe PMC (literature / preprints / patents), ClinicalTrials.gov, bioRxiv |
| Normalisation | working | RxNorm 12,258 drugs · MONDO 23,463 diseases · HGNC 44,987 genes (after veterinary-branch and ontology-scaffolding filtering) |
| Candidate generation | working | with promiscuous-document capping |
| Noise reduction | working | enrichment, known-relationship, diversity gate, FDR, independence |
| Scoring | working | six components, deterministic, fully inspectable |
| Backtest | working | frozen cutoffs, funnel + denominator + threshold sensitivity; one case measured, see below |
| Storage | working | SQLite (`Store` is the only DB-aware module) |
| API / events | working | FastAPI + WebSocket, event types per the brief |
| Demo injection | working | runs through the real pipeline |
| Go event layer | **not built** | Go is not installed here; see "Where Go goes" |
| Frontend | **not built** | the API contract it needs is implemented and documented |

---

## Quick start

```bash
pip install -r requirements.txt

# one-time: build the reference vocabularies (~6 min, downloads RxNorm/MONDO/HGNC)
python scripts/build_reference.py

# run the detector over live evidence for a watchlist
python -m bio_arb.cli scan --drug metformin --drug sildenafil --global-background --store

# freeze it in the past instead
python -m bio_arb.cli scan --drug sildenafil --as-of 2003-12-31 --global-background

# historical validation
python -m bio_arb.cli cases
python -m bio_arb.cli backtest --case sildenafil_pah

# API
python -m bio_arb.cli serve      # http://127.0.0.1:8000/docs

pytest -q
```

---

## How a signal is produced

```
watchlist drug
   |
   v
pass 1: drug-anchored sweep        Europe PMC + ClinicalTrials.gov + bioRxiv
   |
   v
normalisation                      RxNorm / MONDO / HGNC, ambiguity rules,
   |                               ontology roll-up, negation cues
   v
candidate pairs                    drug x disease co-mention
   |
   v
known-relationship filter          time-aware; runs first, it is free
   |
   v
pass 2: pair-anchored sweep        the real evidence behind each candidate
   |
   v
evidence-diversity gate            HARD: >= 2 distinct source types
   |
   v
enrichment + Benjamini-Hochberg    hypergeometric, global background
   |
   v
score                              6 components, threshold, ranked
   |
   v
persisted signal -> REST / WebSocket
```

Each arrow discards candidates, and every count is reported. `GET /funnel`
returns the denominator; the CLI prints it after every run.

---

## The four MVP noise controls

1. **Enrichment over chance.** Never raw co-occurrence. For a pair in a corpus of
   `N` documents with the drug in `K`, the disease in `n`, and both in `a`:
   `expected = K*n/N`, `ratio = a/expected`, and `p = P(X >= a)` under the
   hypergeometric distribution. Counts come from the whole Europe PMC index,
   date-filtered to the cutoff, so the numerator and the denominators describe
   the same universe.
2. **Known-relationship filtering.** Established indications are not discoveries.
   Providers: a curated approval table with recognition years, late-phase trials
   registered before the cutoff, and (live only) openFDA labelling.
3. **Entity normalisation before scoring.** Dictionary matching against real
   vocabularies, with ambiguity rules for acronym case, gene-symbol collisions,
   salt names and generic disease terms.
4. **Hard evidence-diversity gate.** At least 2 distinct source types, as
   eligibility rather than a score weight. Demo evidence never counts.

Stretch controls implemented: Benjamini-Hochberg FDR, author/institution
independence weighting, rule-based stance detection, exponential time decay.

---

## The score

```
Novelty + Biological Relevance + Evidence Diversity + Recency/Velocity
        + Clinical Momentum - Contradictory Evidence
```

**This is a triage score, not a probability and not medical advice.** It ranks
what a human should read first. It has not been calibrated against outcome data.
Every surfaced signal carries the full component breakdown that produced it, and
identical inputs always produce an identical score.

---

## Backtest result (measured, not claimed)

One case has been run end to end against live sources with information frozen at
eight historical cutoffs. Full report: `reports/backtest_sildenafil.json`.

**Case: sildenafil -> pulmonary arterial hypertension**, recognised 2005-06-06
(FDA approval of Revatio). The corpus is swept on the drug plus eight unrelated
control drugs; **the target disease is never named in any query**.

```
frozen cutoff runs                : 8   (1998-12-31 .. 2005-06-01)
candidate pairs evaluated (total) : 58,409
signals surfaced (total)          : 30
cases recovered at threshold 55   : 0 / 1     <- MISS
best target rank among pairs
  clearing every hard gate        : 32 of 96  (at cutoff 2002-12-31)
```

Threshold sensitivity, since the surfacing threshold is the one number in the
system with no principled value:

| threshold | recovered | non-target signals (8 cutoffs) |
|---|---|---|
| 40 | 1/1 | 308 |
| 45 | 0/1 | 164 |
| 55 (default) | 0/1 | 30 |
| 70 | 0/1 | 2 |

**Read this honestly: the detector does not recover this case at a usable
precision.** It finds the pair, gates it correctly, and measures it as
overwhelmingly enriched - at the 2004 cutoff the pair shows 283x enrichment over
chance with q = 6.6e-62 across 24 documents - but it ranks it 32nd rather than
near the top, and only recovers it at a threshold that also admits ~38
non-target signals per cutoff.

### Why it misses, diagnosed

Every pair outranking the target is an **established indication that the
known-relationship filter does not cover**: naproxen -> osteoarthritis,
atorvastatin -> myocardial infarction, vardenafil -> erectile dysfunction. They
are real, well-supported, multi-source, statistically enriched drug-disease
relationships. They are simply not discoveries.

So the limiting factor is **not** the enrichment statistics, the gates, or the
time-freezing, all of which behave correctly. It is the coverage of the
known-relationship filter, which is a hand-compiled seed table of 102 rows
against a pharmacopoeia of thousands. A production version needs a real
indication database (RepoDB, DrugCentral, or RTX-KG2) rather than a seed file;
that is the single highest-value next change, and it is a data problem rather
than an algorithmic one.

A secondary factor: the score's novelty term penalises the target for being
three years old by the 2002-2004 cutoffs, while evidence volume rewards
established pairs. Enrichment strength - by far the most discriminating
statistic available, and the one that separates the target most cleanly - is
used only as a gate, because the brief's score formula does not include it.
Changing that is a deliberate design decision and has not been made unilaterally.

The remaining three cases in `bio_arb/cli.py cases` are defined and runnable but
have not been run to completion here; each costs roughly 20 minutes of live API
calls on a cold cache.

---

## Honest limitations

These are properties of the current system, not TODOs disguised as caveats.

- **Not calibrated.** The score orders candidates. It does not estimate a
  probability of anything, and the weights are chosen, not learned.
- **Stance detection is rule-based**, not a trained classifier. It reads cue
  phrases near mentions within one sentence.
- **The curated indication table is a seed**, hand-compiled from public approval
  records. Years may be off by a year or two. See the header of
  `data/reference/known_indications.tsv`.
- **Conference abstracts are not ingested.** Most major conference abstract
  systems are embargoed and have no public API, so rather than pretend, the
  source type exists in the schema and stays empty.
- **bioRxiv cannot be time-frozen** (its API has no keyword search), so it is
  excluded from backtests; historical preprints come through Europe PMC instead.
- **Backtests before ~2005 are structurally harder**, because trial registration
  was sparse before the 2007 FDAAA mandate and preprint servers did not exist.
  Patents partly fill the gap. This is reported, not worked around.
- **MeSH annotations are off in backtests.** They are assigned and revised after
  publication and would leak later knowledge past the cutoff.
- **Ontology roll-up climbs one level only**, so evidence written at a much
  broader or narrower granularity can still be split.
- **The known-relationship filter is the binding constraint on precision.**
  See the backtest section: with a 102-row seed table, established
  indications dominate the top of the ranking.
- **Only one of the four historical cases has been run to completion.**

---

## Where Go goes

The brief puts Go in charge of ingestion orchestration, concurrency, dedupe,
persistence coordination, and event delivery - the nervous system, not the
scientific brain. Go is not installed in this environment, so that layer is
implemented in Python, but written to be replaced:

- `bio_arb/events.py` defines the event types from the brief and emits flat JSON
  with a `type` discriminator - no Python-specific structure on the wire.
- `bio_arb/api/app.py` is transport only. No handler contains any science.
- `bio_arb/storage/db.py` is the only module that knows about the database.

Replacing the Python event/API layer with a Go service means reimplementing
`EventBus` and the handlers against the same JSON, and leaving `bio_arb/`
untouched.

---

## Layout

```
bio_arb/
  models.py          data contracts + the Funnel (the denominator)
  config.py          every threshold and weight, in one place
  pipeline.py        the detector, end to end
  events.py          event types + in-process bus
  cli.py             scan / backtest / cases / serve
  ingest/            europepmc, clinicaltrials, biorxiv, pair_focus, sweep
  normalize/         lexicon, ambiguity rules, normalizer
  candidates/        pair generation + corpus index
  noise/             enrichment, known, diversity, fdr, stance
  scoring/           score components + decay
  backtest/          historical cases + runner
  storage/           SQLite store
  api/               FastAPI app + service state
data/reference/      built vocabularies + curated indication table
reports/             backtest reports and run logs
```

`CLAUDE.md` holds the engineering rules this build follows.

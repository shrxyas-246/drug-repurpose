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
| Noise reduction | working | enrichment, 45k-relationship known-filter, diversity gate, FDR, independence |
| Scoring | working | six components, deterministic, fully inspectable |
| Backtest | working | frozen cutoffs, funnel + denominator + threshold sensitivity; one case measured, see below |
| Storage | working | SQLite for run state; indication reference is dual-backend (PostgreSQL via `BIOARB_PG_DSN`, else SQLite) |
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

# one-time: import the drug-disease indication reference (~2 min)
python scripts/build_indication_reference.py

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
   Backed by a **45,129-relationship reference** (Open Targets `clinical_indication`,
   ChEMBL-derived, plus a dated curated overlay), keyed on canonical RxNorm and
   MONDO ids with full provenance on every row. Providers: the reference lookup,
   late-phase trials registered before the cutoff, and (live only) openFDA
   labelling. See "The known-relationship reference" below.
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

## The known-relationship reference

The first backtest showed the novelty filter, not the statistics, was the
binding constraint: a 102-row hand-compiled table let established indications
stay in the novel pool. That table is now one *source* inside a real reference
layer.

| | before | after |
|---|---|---|
| relationships | 102 | **45,129** |
| distinct drugs | 54 | **2,975** |
| distinct diseases | 60 | **2,571** |
| sources | 1 (hand-written) | 2 (Open Targets + curated overlay) |
| provenance per row | none | source, source ids, relationship type, phase, version, import time |
| lookup | dict of names | indexed `(drug_id, disease_id)` in SQL |

**Source: Open Targets Platform `clinical_indication`** (EMBL-EBI, CC0), which
redistributes ChEMBL's curated drug-indication assertions as versioned bulk
Parquet. Chosen because 81% of its disease identifiers are *already* MONDO -
the identifier space this pipeline normalises to - so diseases map by
identifier, not by fuzzy name matching. `maxClinicalStage` distinguishes an
approved indication from a phase-1 investigation. RTX-KG2 was considered and
rejected for the MVP: it is a multi-gigabyte graph dump whose drug-disease
edges are themselves aggregated from ChEMBL, and it would mean standing up graph
infrastructure the brief defers. The store's `source` column exists so RTX-KG2,
DrugCentral or repoDB can be added later without touching the filter.

Normalisation runs through the pipeline's own lexicon, not a parallel path:

```
OT drugId (CHEMBL*) -> name / synonyms / trade names -> RxNorm lexicon -> RXCUI:*
OT diseaseId        -> MONDO id, or MONDO xref index -> MONDO:*
```

Coverage: **55.2%** of the 86,468 source assertions normalise to a canonical
pair. The losses are reported, not hidden: 24,427 rows are drugs absent from
RxNorm's ingredient vocabulary (largely biologics and experimental compounds)
and 11,123 are disease identifiers with no MONDO equivalent.

Because the normaliser rolls disease mentions up one ontology level, the lookup
also consults immediate MONDO parents and children, so an approval recorded
against a narrow subtype still settles a candidate sitting on the broader term.

### The dating problem, stated plainly

**No public indication reference of usable scale dates its assertions.** Open
Targets and ChEMBL both record *that* a drug treats a disease, never *since
when*. Inside a backtest that forces an explicit choice, so the policy is a
setting rather than a buried assumption:

| policy | undated rows | leak-free? |
|---|---|---|
| `dated_only` (default when frozen) | never suppress | yes |
| `approved_only` | suppress if approved indication | no - anachronistic |
| `suppress_all` (default when live) | always suppress | n/a - "known now" is the right question live |

---

## Backtest: before and after the reference layer

Identical protocol in all three runs - same case, same 8 cutoffs, same control
drugs, same threshold (55), same scoring weights, same enrichment.

| | before (102-row seed) | after, `dated_only` | after, `approved_only` |
|---|---|---|---|
| candidate pairs evaluated | 58,409 | 61,015 | 61,903 |
| known relationships suppressed | ~2,000 | 2,515 | **8,648** |
| signals surfaced (8 cutoffs) | 30 | 44 | **19** |
| target best rank | 32 of 96 | 31 of 115 | suppressed |
| recovered at threshold 55 | 0/1 | 0/1 | 0/1 |
| lowest threshold that recovers | 40 | 45 | never |

**The case is still missed, and the reference layer did not fix it.** Under the
leak-free policy the reference barely moves the result, because the 45,029
Open Targets rows are undated and `dated_only` will not use them. Under
`approved_only` selectivity improves sharply - surfaced signals drop from 44 to
19 - but the target is itself an approved indication today, so it is suppressed
at every cutoff from 2000 onward and the case becomes unmeasurable.

### Why the target is outranked

At its best cutoff (2003-12-31) the target ranks 31 of 115 eligible pairs, with
198x enrichment and q = 4.3e-29 over 26 documents. Of the 30 pairs above it,
**24 (80%) are established indications that the reference correctly identifies**
- atorvastatin -> myocardial infarction, naproxen -> osteoarthritis,
aspirin -> rheumatoid arthritis, tadalafil -> erectile dysfunction and so on.
They are undated, so a leak-free backtest cannot use them to suppress.

Removing those 24 would put the target at roughly rank 7 of 91. The remaining
six are genuine research pairings, not obvious errors.

**Conclusion: the reference layer is correct and materially more credible, but
indication-level dating - not reference coverage - is now the binding
constraint on the historical measurement.** Scoring has deliberately not been
changed.

---

## Honest limitations

These are properties of the current system, not TODOs disguised as caveats.

- **Not calibrated.** The score orders candidates. It does not estimate a
  probability of anything, and the weights are chosen, not learned.
- **Stance detection is rule-based**, not a trained classifier. It reads cue
  phrases near mentions within one sentence.
- **The curated table is now only the dated overlay** on a 45,129-row reference.
  Its years are hand-compiled and may be off by a year or two. See the header of
  `data/reference/known_indications.tsv`.
- **The reference has no indication-level dates**, which is the single biggest
  limit on backtest precision. See "The dating problem" above.
- **34.7% of reference drugs map to RxNorm**; biologics and experimental
  compounds are largely absent from RxNorm's ingredient vocabulary.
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

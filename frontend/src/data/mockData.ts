/**
 * DEMO FIXTURES — offline fallback only.
 *
 * These exist so the interface still demonstrates the pipeline when the
 * backend or the network is unavailable. Three rules govern this file:
 *
 *  1. Every record is labelled `demo` in its source type and carries a
 *     DEMO FIXTURE marker. It must never be presentable as a real publication.
 *  2. The numbers are the shape the backend produces, not invented science.
 *     The sildenafil / pulmonary arterial hypertension pairing is used because
 *     it is a documented historical repurposing case, and the fixture states
 *     that plainly rather than implying a fresh discovery.
 *  3. Nothing here is used when the backend answers. `DEMO_MODE` gates it.
 */

import type { Evidence, TimelinePoint } from "@/types/evidence";
import type {
  FeedbackAction,
  Funnel,
  Signal,
  SignalListResponse,
  SourceStatus,
  SystemHealth,
} from "@/types/signal";

export const DEMO_NOTICE =
  "DEMO FIXTURE — deterministic local data, not a live source reading.";

const funnel: Funnel = {
  evidenceIngested: 2012,
  evidenceWithEntities: 1987,
  pairsEvaluated: 7719,
  afterKnownFilter: 7338,
  afterDiversityGate: 363,
  afterEnrichment: 117,
  afterScoreThreshold: 6,
  surfaced: 6,
  suppressedKnown: 381,
  suppressedEnrichment: 246,
  suppressedDiversity: 6975,
  suppressedScore: 111,
};

function makeSignal(over: Partial<Signal> & { id: string }): Signal {
  return {
    drugId: "RXCUI:136411",
    drugName: "sildenafil",
    diseaseId: "MONDO:0015924",
    diseaseName: "pulmonary arterial hypertension",
    score: 45.7,
    novelty: 12.5,
    biologicalRelevance: 73.6,
    evidenceDiversity: 80,
    clinicalMomentum: 0,
    recencyVelocity: 59.6,
    contradictionPenalty: 0,
    enrichment: 198.2,
    enrichmentP: 9.08e-30,
    enrichmentQ: 4.28e-29,
    evidenceGrowth: 1.98,
    firstSeenAt: "2000-06-01T00:00:00Z",
    lastUpdatedAt: "2003-12-01T00:00:00Z",
    sourceTypes: ["literature", "patent"],
    status: "surfaced",
    suppressionReason: "",
    evidenceIds: ["demo-ev-1", "demo-ev-2", "demo-ev-3"],
    stratum: "best_historical",
    breakdown: {
      novelty: 12.5,
      biologicalRelevance: 73.6,
      evidenceDiversity: 80,
      recencyVelocity: 59.6,
      clinicalMomentum: 0,
      contradictionPenalty: 0,
      total: 45.7,
      weights: {
        novelty: 0.22,
        biological_relevance: 0.2,
        evidence_diversity: 0.2,
        recency_velocity: 0.2,
        clinical_momentum: 0.18,
        contradiction: 0.25,
      },
      notes: [
        "novelty: first seen 1247d ago (freshness 0.31) x thinness 0.41 over 28 document(s)",
        "biological relevance: 4 gene(s) in the pair's own evidence, 4 shared",
        "evidence diversity: 2 source type(s), 22 venue(s)",
        "recency/velocity: decayed mass 10.06 (independence weight 0.87), growth 1.98x",
        "clinical momentum: no registered trials",
        "contradiction: 0/28 document(s) read as contradicting",
      ],
    },
    ...over,
  };
}

const signals: Signal[] = [
  makeSignal({ id: "demo-signal-1" }),
  makeSignal({
    id: "demo-signal-2",
    drugId: "RXCUI:10432",
    drugName: "thalidomide",
    diseaseId: "MONDO:0009693",
    diseaseName: "plasma cell myeloma",
    score: 58.2,
    novelty: 64.1,
    clinicalMomentum: 24,
    enrichment: 96.4,
    enrichmentQ: 1.2e-18,
    sourceTypes: ["literature", "trial"],
    evidenceIds: ["demo-ev-1", "demo-ev-2"],
  }),
  makeSignal({
    id: "demo-signal-3",
    drugId: "RXCUI:1373478",
    drugName: "dimethyl fumarate",
    diseaseId: "MONDO:0005301",
    diseaseName: "multiple sclerosis",
    score: 51.4,
    novelty: 71.8,
    evidenceDiversity: 60,
    enrichment: 44.7,
    enrichmentQ: 3.4e-11,
    sourceTypes: ["literature", "preprint"],
    evidenceIds: ["demo-ev-3"],
  }),
];

const evidence: Evidence[] = [
  {
    id: "demo-ev-1",
    sourceType: "demo",
    sourceId: "DEMO:0001",
    title: "DEMO FIXTURE — vasodilatory response observed in pulmonary vasculature",
    abstract:
      "Deterministic demo record used when no backend is reachable. It stands in for a literature record and carries no real publication identity.",
    publishedAt: "2002-03-14T00:00:00Z",
    venue: "Demo fixture set",
    authors: ["Demo Fixture"],
    institutions: ["Local fixture"],
    url: "",
    entities: {
      drugs: ["sildenafil"],
      diseases: ["pulmonary arterial hypertension"],
      genes: ["PDE5A", "NOS3"],
      proteins: [],
      pathways: [],
    },
    stance: "supporting",
    meta: { fixture: true },
  },
  {
    id: "demo-ev-2",
    sourceType: "demo",
    sourceId: "DEMO:0002",
    title: "DEMO FIXTURE — registry record describing an interventional study",
    abstract:
      "Deterministic demo record standing in for a trial registration. Not a real registry entry.",
    publishedAt: "2003-01-09T00:00:00Z",
    venue: "Demo fixture set",
    authors: [],
    institutions: ["Local fixture"],
    url: "",
    entities: {
      drugs: ["sildenafil"],
      diseases: ["pulmonary arterial hypertension"],
      genes: [],
      proteins: [],
      pathways: [],
    },
    stance: "supporting",
    meta: { fixture: true, phase_rank: 3 },
  },
  {
    id: "demo-ev-3",
    sourceType: "demo",
    sourceId: "DEMO:0003",
    title: "DEMO FIXTURE — mechanistic note on cGMP signalling",
    abstract:
      "Deterministic demo record standing in for a preprint. Not a real preprint.",
    publishedAt: "2003-11-02T00:00:00Z",
    venue: "Demo fixture set",
    authors: ["Demo Fixture"],
    institutions: ["Local fixture"],
    url: "",
    entities: {
      drugs: ["sildenafil"],
      diseases: ["pulmonary arterial hypertension"],
      genes: ["PDE5A"],
      proteins: [],
      pathways: [],
    },
    stance: "neutral",
    meta: { fixture: true },
  },
];

/* ----------------------------------------------------------- accessors -- */

export function demoSignalList(status: string): SignalListResponse {
  const filtered =
    status === "all" ? signals : signals.filter((s) => s.status === status);
  return {
    run: {
      runId: "demo-run",
      asOf: "2003-12-31T00:00:00Z",
      createdAt: new Date().toISOString(),
      funnel,
      notes: [DEMO_NOTICE],
    },
    funnel,
    // The fixture set is small enough that every record is in the working set,
    // so the accounting is one stratum rather than a fabricated blend.
    curation: {
      mode: "curated",
      matched: filtered.length,
      selected: filtered.length,
      target: filtered.length,
      recentScoreFloor: 45,
      strata: { best_historical: filtered.length },
      explanation: { best_historical: "highest scoring signals of any age" },
    },
    corpusTotal: signals.length,
    lastSyncedAt: new Date().toISOString(),
    corpusVersion: "demo",
    count: filtered.length,
    total: filtered.length,
    limit: 50,
    offset: 0,
    hasMore: false,
    signals: filtered,
    disclaimer:
      "Scores are triage signals for expert review, not probabilities and not medical advice.",
  };
}

export function demoFacets() {
  const sources = unique(signals.flatMap((s) => s.sourceTypes));
  const statuses = unique(signals.map((s) => s.status));
  return {
    runId: "demo-run",
    statuses,
    sourceTypes: sources,
    scoreMin: Math.min(...signals.map((s) => s.score)),
    scoreMax: Math.max(...signals.map((s) => s.score)),
    updatedMin: "2003-01-09T00:00:00Z",
    updatedMax: "2003-12-01T00:00:00Z",
    total: signals.length,
    // The directory is built from the fixtures themselves, for the same reason
    // the live one is built from stored data: a filter with nothing behind it
    // is worse than no filter. Values only - see FilterModal on why there are
    // no counts here.
    categories: [
      {
        id: "drug",
        label: "Drug",
        group: "Therapeutic",
        source: "normalized drug entity (RxNorm)",
        options: unique(signals.map((s) => s.drugName)),
      },
      {
        id: "disease",
        label: "Disease / indication",
        group: "Indication",
        source: "normalized disease entity (MONDO)",
        options: unique(signals.map((s) => s.diseaseName)),
      },
      {
        id: "source_type",
        label: "Evidence type",
        group: "Evidence",
        source: "source type of the supporting records",
        options: sources,
      },
      {
        id: "gene",
        label: "Gene / target",
        group: "Mechanism",
        source: "genes extracted from the pair's evidence",
        options: unique(evidence.flatMap((e) => e.entities.genes)),
      },
      {
        id: "venue",
        label: "Journal / registry",
        group: "Evidence",
        source: "publication venue of the supporting records",
        options: unique(evidence.map((e) => e.venue).filter(Boolean)),
      },
    ],
    scalars: [
      {
        id: "score",
        label: "Signal score",
        group: "Confidence",
        min: Math.min(...signals.map((s) => s.score)),
        max: Math.max(...signals.map((s) => s.score)),
        measured: signals.length,
      },
      {
        id: "n_evidence",
        label: "Supporting documents",
        group: "Evidence",
        min: Math.min(...signals.map((s) => s.evidenceIds.length)),
        max: Math.max(...signals.map((s) => s.evidenceIds.length)),
        measured: signals.length,
      },
    ],
    lastSyncedAt: new Date().toISOString(),
    corpusVersion: "demo",
  };
}

/** Distinct values, alphabetically - the shape the facet directory uses. */
function unique(values: string[]): string[] {
  return [...new Set(values)].sort((a, b) => a.localeCompare(b));
}

export function demoSignal(id: string) {
  const signal = signals.find((s) => s.id === id) ?? signals[0];
  return { signal, feedback: [] };
}

export function demoEvidence(_id: string): Evidence[] {
  return evidence;
}

export function demoTimeline(_id: string): TimelinePoint[] {
  return evidence.map((item, index) => ({
    at: item.publishedAt,
    cumulativeEvidence: index + 1,
    sourceType: item.sourceType,
    title: item.title,
    url: item.url,
    evidenceId: item.id,
  }));
}

export function demoFeedback(action: FeedbackAction): Record<string, number> {
  return { [action]: 1 };
}

export function demoHealth(): SystemHealth {
  return {
    status: "ok",
    database: "demo fixtures (no backend)",
    counts: { runs: 1, evidence: evidence.length, signals: signals.length, feedback: 0 },
    latestRun: {
      runId: "demo-run",
      asOf: "2003-12-31T00:00:00Z",
      createdAt: new Date().toISOString(),
      funnel,
      notes: [DEMO_NOTICE],
    },
    lexiconLoaded: true,
    eventsEmitted: {},
    lastSyncedAt: new Date().toISOString(),
    corpusVersion: "demo",
  };
}

export function demoFunnelDetail() {
  return {
    funnel,
    explanation: {
      pairs_evaluated: "every drug-disease pair that co-occurred at least once",
      after_known_filter: "pairs that are not already an established indication",
      after_diversity_gate: "pairs backed by >= 2 distinct source types",
      after_enrichment: "pairs co-occurring more than chance predicts",
      surfaced: "pairs scoring >= 55",
    },
    metrics: {},
    notes: [DEMO_NOTICE],
  };
}

export function demoSourceStatus(): SourceStatus[] {
  const at = new Date().toISOString();
  return [
    {
      source: "fixtures",
      label: "Local demo fixtures",
      status: "online",
      lastCheckedAt: at,
      freshness: "deterministic",
      detail: DEMO_NOTICE,
    },
    {
      source: "europepmc",
      label: "Europe PMC",
      status: "unknown",
      lastCheckedAt: null,
      freshness: "not checked",
      detail: "Demo mode: live sources are not contacted",
    },
    {
      source: "clinicaltrials",
      label: "ClinicalTrials.gov",
      status: "unknown",
      lastCheckedAt: null,
      freshness: "not checked",
      detail: "Demo mode: live sources are not contacted",
    },
  ];
}

export function demoInject(payload: { title: string }) {
  return {
    ok: true,
    detail: `fixture accepted: ${payload.title.slice(0, 40)}`,
    changed: 1,
  };
}

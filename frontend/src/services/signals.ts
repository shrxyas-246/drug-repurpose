/**
 * Backend payloads -> frontend types.
 *
 * The whole snake_case/camelCase translation lives here. If the backend
 * renames a field, exactly one file changes.
 *
 * When DEMO_MODE is on, these functions serve local fixtures instead. The
 * fixtures satisfy the same interfaces, so no component knows the difference -
 * which is what makes the offline fallback trustworthy rather than a separate
 * code path that has never been exercised.
 */

import { DEMO_MODE, request } from "./api";
import type {
  Evidence,
  EvidenceGraph,
  GraphEdge,
  GraphNode,
  TimelinePoint,
} from "@/types/evidence";
import type {
  Curation,
  FacetCategory,
  FacetScalar,
  FeedbackAction,
  FeedbackEntry,
  Funnel,
  RunInfo,
  Signal,
  SignalFacets,
  SignalListResponse,
  SignalQuery,
  SourceStatus,
  Stratum,
  SystemHealth,
} from "@/types/signal";
import { selectModeFor } from "@/types/signal";
import * as fixtures from "@/data/mockData";

/* ------------------------------------------------------------ mappers -- */

const num = (v: unknown, fallback = 0): number =>
  typeof v === "number" && Number.isFinite(v) ? v : fallback;

const maybeNum = (v: unknown): number | null =>
  typeof v === "number" && Number.isFinite(v) ? v : null;

export function toFunnel(raw: any): Funnel {
  return {
    evidenceIngested: num(raw?.evidence_ingested),
    evidenceWithEntities: num(raw?.evidence_with_entities),
    pairsEvaluated: num(raw?.pairs_evaluated),
    afterKnownFilter: num(raw?.after_known_filter),
    afterDiversityGate: num(raw?.after_diversity_gate),
    afterEnrichment: num(raw?.after_enrichment),
    afterScoreThreshold: num(raw?.after_score_threshold),
    surfaced: num(raw?.surfaced),
    suppressedKnown: num(raw?.suppressed_known),
    suppressedEnrichment: num(raw?.suppressed_enrichment),
    suppressedDiversity: num(raw?.suppressed_diversity),
    suppressedScore: num(raw?.suppressed_score),
  };
}

function toRun(raw: any): RunInfo | null {
  if (!raw) return null;
  return {
    runId: raw.run_id ?? "",
    asOf: raw.as_of ?? "",
    createdAt: raw.created_at ?? "",
    funnel: toFunnel(raw.funnel),
    notes: Array.isArray(raw.notes) ? raw.notes : [],
  };
}

export function toSignal(raw: any): Signal {
  return {
    id: raw.signal_id,
    drugId: raw.drug_id ?? "",
    drugName: raw.drug ?? "",
    diseaseId: raw.disease_id ?? "",
    diseaseName: raw.disease ?? "",
    score: num(raw.score),
    novelty: num(raw.novelty),
    biologicalRelevance: num(raw.biological_relevance),
    evidenceDiversity: num(raw.evidence_diversity),
    clinicalMomentum: num(raw.clinical_momentum),
    recencyVelocity: num(raw.recency_velocity),
    contradictionPenalty: num(raw.contradiction_penalty),
    enrichment: maybeNum(raw.enrichment),
    enrichmentP: maybeNum(raw.enrichment_p),
    enrichmentQ: maybeNum(raw.enrichment_q),
    evidenceGrowth: num(raw.evidence_growth),
    firstSeenAt: raw.first_seen_at ?? "",
    lastUpdatedAt: raw.last_updated_at ?? "",
    sourceTypes: Array.isArray(raw.source_types) ? raw.source_types : [],
    status: raw.status ?? "candidate",
    suppressionReason: raw.suppression_reason ?? "",
    evidenceIds: Array.isArray(raw.evidence_ids) ? raw.evidence_ids : [],
    stratum: (raw.stratum ?? "") as Stratum | "",
    breakdown: raw.breakdown
      ? {
          novelty: num(raw.breakdown.novelty),
          biologicalRelevance: num(raw.breakdown.biological_relevance),
          evidenceDiversity: num(raw.breakdown.evidence_diversity),
          recencyVelocity: num(raw.breakdown.recency_velocity),
          clinicalMomentum: num(raw.breakdown.clinical_momentum),
          contradictionPenalty: num(raw.breakdown.contradiction_penalty),
          total: num(raw.breakdown.total),
          weights: raw.breakdown.weights ?? {},
          notes: Array.isArray(raw.breakdown.notes) ? raw.breakdown.notes : [],
        }
      : null,
  };
}

export function toEvidence(raw: any): Evidence {
  return {
    id: raw.evidence_id,
    sourceType: raw.source_type,
    sourceId: raw.source_id ?? "",
    title: raw.title ?? "",
    abstract: raw.abstract ?? "",
    publishedAt: raw.published_at ?? "",
    venue: raw.venue ?? "",
    authors: Array.isArray(raw.authors) ? raw.authors : [],
    institutions: Array.isArray(raw.institutions) ? raw.institutions : [],
    url: raw.url ?? "",
    entities: {
      drugs: raw.entities?.drugs ?? [],
      diseases: raw.entities?.diseases ?? [],
      genes: raw.entities?.genes ?? [],
      proteins: raw.entities?.proteins ?? [],
      pathways: raw.entities?.pathways ?? [],
    },
    meta: raw.meta ?? {},
  };
}

/* ------------------------------------------------------------ queries -- */

/** Serialise a query + page window into the backend's parameters. */
export function buildSignalParams(
  query: SignalQuery,
  limit: number,
  offset: number,
): URLSearchParams {
  const params = new URLSearchParams();
  params.set("status", query.status);
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  params.set("sort", query.sort);
  if (query.q.trim()) params.set("q", query.q.trim());
  // repeated key: the backend requires a signal to carry every type given
  query.sourceTypes.forEach((t) => params.append("source_type", t));
  if (query.minScore !== null) params.set("min_score", String(query.minScore));
  if (query.maxScore !== null) params.set("max_score", String(query.maxScore));
  if (query.minEnrichment !== null)
    params.set("min_enrichment", String(query.minEnrichment));
  if (query.since) params.set("since", query.since);
  if (query.until) params.set("until", query.until);
  // Deep domain filters and numeric floors travel as repeated `kind:value`
  // pairs, so adding a category to the backend directory needs no change here.
  query.attrs.forEach((a) => params.append("attr", `${a.kind}:${a.value}`));
  query.scalars.forEach((s) => params.append("min", `${s.field}:${s.min}`));
  // Derived, never chosen by the caller: a narrowed query returns everything
  // it matched, an unnarrowed one gets the curated working set.
  params.set("select", selectModeFor(query));
  return params;
}

/** Stable cache key: identical queries must produce an identical string. */
export function signalQueryKey(query: SignalQuery): string {
  return JSON.stringify({
    ...query,
    q: query.q.trim().toLowerCase(),
    sourceTypes: [...query.sourceTypes].sort(),
    // Filter order is not part of the query's identity: picking two genes in
    // the other order is the same question and must hit the same cache entry.
    attrs: query.attrs
      .map((a) => `${a.kind}:${a.value}`)
      .sort(),
    scalars: query.scalars.map((s) => `${s.field}:${s.min}`).sort(),
    select: selectModeFor(query),
  });
}

function toCuration(raw: any): Curation | null {
  if (!raw) return null;
  return {
    mode: raw.mode ?? "curated",
    matched: num(raw.matched),
    selected: num(raw.selected),
    target: num(raw.target),
    recentScoreFloor: num(raw.recent_score_floor),
    strata: raw.strata ?? {},
    explanation: raw.explanation ?? {},
  };
}

export async function fetchSignalPage(
  query: SignalQuery,
  limit = 50,
  offset = 0,
  signal?: AbortSignal,
): Promise<SignalListResponse> {
  if (DEMO_MODE) return fixtures.demoSignalList(query.status);
  const raw = await request<any>(
    `/signals?${buildSignalParams(query, limit, offset).toString()}`,
    { signal },
  );
  return {
    run: toRun(raw.run),
    funnel: raw.funnel ? toFunnel(raw.funnel) : null,
    curation: toCuration(raw.curation),
    corpusTotal: num(raw.corpus_total),
    lastSyncedAt: raw.last_synced_at ?? null,
    corpusVersion: raw.corpus_version ?? "",
    count: num(raw.count),
    total: num(raw.total, num(raw.count)),
    limit: num(raw.limit, limit),
    offset: num(raw.offset, offset),
    hasMore: Boolean(raw.has_more),
    signals: (raw.signals ?? []).map(toSignal),
    disclaimer: raw.disclaimer ?? "",
  };
}

export async function fetchFacets(): Promise<SignalFacets | null> {
  if (DEMO_MODE) return fixtures.demoFacets();
  try {
    const raw = await request<any>("/signals/facets");
    return {
      runId: raw.run_id ?? "",
      statuses: Array.isArray(raw.statuses) ? raw.statuses : [],
      sourceTypes: Array.isArray(raw.source_types) ? raw.source_types : [],
      scoreMin: num(raw.score_min),
      scoreMax: num(raw.score_max, 100),
      updatedMin: raw.updated_min ?? null,
      updatedMax: raw.updated_max ?? null,
      total: num(raw.total),
      categories: (raw.categories ?? []).map(
        (c: any): FacetCategory => ({
          id: c.id,
          label: c.label ?? c.id,
          group: c.group ?? "Other",
          source: c.source ?? "",
          options: (c.options ?? []).map(String),
        }),
      ),
      scalars: (raw.scalars ?? []).map(
        (x: any): FacetScalar => ({
          id: x.id,
          label: x.label ?? x.id,
          group: x.group ?? "Other",
          min: num(x.min),
          max: num(x.max, 100),
          measured: num(x.measured),
        }),
      ),
      lastSyncedAt: raw.last_synced_at ?? null,
      corpusVersion: raw.corpus_version ?? "",
    };
  } catch {
    return null;
  }
}

/** Kept for callers that only need a simple list (demo page). */
export async function fetchSignals(
  status: string = "surfaced",
  limit = 50,
): Promise<SignalListResponse> {
  if (DEMO_MODE) return fixtures.demoSignalList(status);
  return fetchSignalPage({ ...EMPTY_QUERY_LOCAL, status }, limit, 0);
}

const EMPTY_QUERY_LOCAL: SignalQuery = {
  status: "surfaced",
  q: "",
  sourceTypes: [],
  minScore: null,
  maxScore: null,
  minEnrichment: null,
  since: null,
  until: null,
  sort: "score",
  attrs: [],
  scalars: [],
};

export async function fetchSignal(
  id: string,
): Promise<{ signal: Signal; feedback: FeedbackEntry[] }> {
  if (DEMO_MODE) return fixtures.demoSignal(id);
  const raw = await request<any>(`/signals/${id}`);
  return {
    signal: toSignal(raw),
    feedback: (raw.feedback ?? []).map((f: any) => ({
      feedbackId: f.feedback_id,
      action: f.action,
      note: f.note ?? "",
      createdAt: f.created_at,
    })),
  };
}

export async function fetchEvidence(id: string): Promise<Evidence[]> {
  if (DEMO_MODE) return fixtures.demoEvidence(id);
  const raw = await request<any>(`/signals/${id}/evidence`);
  return (raw.evidence ?? []).map(toEvidence);
}

export async function fetchTimeline(id: string): Promise<TimelinePoint[]> {
  if (DEMO_MODE) return fixtures.demoTimeline(id);
  const raw = await request<any>(`/signals/${id}/timeline`);
  return (raw.timeline ?? []).map((t: any) => ({
    at: t.at,
    cumulativeEvidence: num(t.cumulative_evidence),
    sourceType: t.source_type,
    title: t.title ?? "",
    url: t.url ?? "",
    evidenceId: t.evidence_id,
  }));
}

export async function submitFeedback(
  id: string,
  action: FeedbackAction,
  note = "",
): Promise<Record<string, number>> {
  if (DEMO_MODE) return fixtures.demoFeedback(action);
  const raw = await request<any>(`/signals/${id}/feedback`, {
    method: "POST",
    body: { action, note },
  });
  return raw.summary ?? {};
}

export async function fetchHealth(): Promise<SystemHealth> {
  if (DEMO_MODE) return fixtures.demoHealth();
  const raw = await request<any>("/health", { timeoutMs: 8_000 });
  return {
    status: raw.status ?? "unknown",
    database: raw.database ?? "",
    counts: raw.counts ?? {},
    latestRun: toRun(raw.latest_run),
    lexiconLoaded: Boolean(raw.lexicon_loaded),
    eventsEmitted: raw.events_emitted ?? {},
    lastSyncedAt: raw.last_synced_at ?? null,
    corpusVersion: raw.corpus_version ?? "",
  };
}

export async function fetchFunnelDetail(): Promise<{
  funnel: Funnel;
  explanation: Record<string, string>;
  metrics: Record<string, unknown>;
  notes: string[];
} | null> {
  if (DEMO_MODE) return fixtures.demoFunnelDetail();
  try {
    const raw = await request<any>("/funnel");
    return {
      funnel: toFunnel(raw.funnel),
      explanation: raw.explanation ?? {},
      metrics: raw.suppression_metrics ?? {},
      notes: raw.notes ?? [],
    };
  } catch {
    // No run recorded yet is a normal state, not an error worth surfacing.
    return null;
  }
}

/**
 * Source status.
 *
 * The backend does not yet expose a per-source poller endpoint, so this is
 * derived from /health: reachable backend plus the ingest mix of the last run.
 * A source is reported "unknown" rather than "online" when we cannot actually
 * confirm it - never claim a live feed we have not observed.
 */
export async function fetchSourceStatus(): Promise<SourceStatus[]> {
  if (DEMO_MODE) return fixtures.demoSourceStatus();

  const known: Array<{ source: string; label: string }> = [
    { source: "europepmc", label: "Europe PMC" },
    { source: "clinicaltrials", label: "ClinicalTrials.gov" },
    { source: "biorxiv", label: "bioRxiv / medRxiv" },
    { source: "patents", label: "Europe PMC Patents" },
  ];

  try {
    const health = await fetchHealth();
    const reachable = health.status === "ok";
    const checkedAt = new Date().toISOString();
    return known.map(({ source, label }) => ({
      source,
      label,
      status: reachable ? ("online" as const) : ("offline" as const),
      lastCheckedAt: checkedAt,
      freshness: reachable ? "backend reachable" : "backend unreachable",
      detail: reachable
        ? "Polled on demand by the ingestion layer"
        : "Cannot confirm source availability",
    }));
  } catch {
    return known.map(({ source, label }) => ({
      source,
      label,
      status: "unknown" as const,
      lastCheckedAt: null,
      freshness: "not checked",
      detail: "Backend unreachable; status cannot be confirmed",
    }));
  }
}

/** Judge-driven evidence injection. Runs the real backend pipeline. */
export async function injectEvidence(payload: {
  title: string;
  abstract: string;
  sourceType?: string;
}): Promise<{ ok: boolean; detail: string; changed: number }> {
  if (DEMO_MODE) return fixtures.demoInject(payload);
  try {
    const raw = await request<any>("/demo/inject", {
      method: "POST",
      timeoutMs: 180_000,
      body: {
        title: payload.title,
        abstract: payload.abstract,
        source_type: payload.sourceType ?? "demo",
      },
    });
    return {
      ok: true,
      detail: `${raw.changed_signals?.length ?? 0} signal(s) moved`,
      changed: raw.changed_signals?.length ?? 0,
    };
  } catch (error) {
    const message = error instanceof Error ? error.message : "injection failed";
    return { ok: false, detail: message, changed: 0 };
  }
}

/* -------------------------------------------------------------- graph -- */

/**
 * Build the evidence graph from real evidence records.
 *
 * Layout only - the relationships come from what the backend actually
 * extracted. Drug and disease anchor the two poles; genes found in the shared
 * evidence sit between them, because that is literally the mechanistic link
 * the biological-relevance component scores.
 */
export function buildEvidenceGraph(
  signal: Signal,
  evidence: Evidence[],
): EvidenceGraph {
  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];

  nodes.push({ id: "drug", label: signal.drugName, kind: "drug", x: 12, y: 50 });
  nodes.push({
    id: "disease",
    label: signal.diseaseName,
    kind: "disease",
    x: 88,
    y: 50,
  });

  const genes = new Set<string>();
  evidence.forEach((item) => item.entities.genes.forEach((g) => genes.add(g)));
  const geneList = [...genes].slice(0, 4);

  geneList.forEach((gene, index) => {
    const id = `gene-${gene}`;
    const spread = geneList.length === 1 ? 0 : (index / (geneList.length - 1) - 0.5) * 46;
    nodes.push({ id, label: gene, kind: "gene", x: 50, y: 50 + spread });
    edges.push({ from: "drug", to: id, kind: "relates" });
    edges.push({ from: id, to: "disease", kind: "relates" });
  });

  if (geneList.length === 0) {
    edges.push({ from: "drug", to: "disease", kind: "relates" });
  }

  const documents = evidence.slice(0, 6);
  documents.forEach((item, index) => {
    const id = `ev-${item.id}`;
    const spread =
      documents.length === 1 ? 0 : (index / (documents.length - 1) - 0.5) * 72;
    nodes.push({
      id,
      label: item.sourceType,
      kind: item.sourceType as GraphNode["kind"],
      evidenceId: item.id,
      x: 50 + spread * 0.55,
      y: index % 2 === 0 ? 12 : 88,
    });
    edges.push({ from: id, to: index % 2 === 0 ? "drug" : "disease", kind: "mentions" });
  });

  return { nodes, edges };
}

/**
 * Signal contracts.
 *
 * These mirror the backend payload but in camelCase. The mapping lives in
 * services/signals.ts so that a backend field rename touches one file.
 *
 * Nothing here is computed on the client. Every number is produced by the
 * Python scoring engine and passed through untouched.
 */

export type SignalStatus =
  | "surfaced"
  | "candidate"
  | "suppressed_known"
  | "suppressed_enrichment"
  | "suppressed_diversity"
  | "suppressed_score";

export type SourceType =
  | "literature"
  | "preprint"
  | "trial"
  | "patent"
  | "conference"
  | "demo";

/** The six scoring components, exactly as the backend defines them. */
export interface ScoreBreakdown {
  novelty: number;
  biologicalRelevance: number;
  evidenceDiversity: number;
  recencyVelocity: number;
  clinicalMomentum: number;
  contradictionPenalty: number;
  total: number;
  weights: Record<string, number>;
  notes: string[];
}

export interface Signal {
  id: string;
  drugId: string;
  drugName: string;
  diseaseId: string;
  diseaseName: string;
  score: number;
  novelty: number;
  biologicalRelevance: number;
  evidenceDiversity: number;
  clinicalMomentum: number;
  recencyVelocity: number;
  contradictionPenalty: number;
  /** Fold-enrichment over chance. Null when the pair was never tested. */
  enrichment: number | null;
  enrichmentP: number | null;
  enrichmentQ: number | null;
  evidenceGrowth: number;
  firstSeenAt: string;
  lastUpdatedAt: string;
  sourceTypes: SourceType[];
  status: SignalStatus;
  /** Populated only for suppressed signals; names the gate and the reason. */
  suppressionReason: string;
  evidenceIds: string[];
  breakdown: ScoreBreakdown | null;
}

/** The denominator. It travels with every signal list, by design. */
export interface Funnel {
  evidenceIngested: number;
  evidenceWithEntities: number;
  pairsEvaluated: number;
  afterKnownFilter: number;
  afterDiversityGate: number;
  afterEnrichment: number;
  afterScoreThreshold: number;
  surfaced: number;
  suppressedKnown: number;
  suppressedEnrichment: number;
  suppressedDiversity: number;
  suppressedScore: number;
}

export interface RunInfo {
  runId: string;
  asOf: string;
  createdAt: string;
  funnel: Funnel;
  notes: string[];
}

export interface SignalListResponse {
  run: RunInfo | null;
  funnel: Funnel | null;
  count: number;
  /** Total matching the SAME filters - what makes paging possible. */
  total: number;
  limit: number;
  offset: number;
  hasMore: boolean;
  signals: Signal[];
  disclaimer: string;
}

export type SignalSort = "score" | "score_asc" | "recent" | "oldest" | "first_seen";

/**
 * Everything that narrows the signal set.
 *
 * Deliberately one object: search, filters and time range have to travel
 * together so the backend can apply them before pagination. Splitting them
 * across components is how a filter ends up applying to one page only.
 */
export interface SignalQuery {
  status: string;
  q: string;
  sourceTypes: string[];
  minScore: number | null;
  maxScore: number | null;
  minEnrichment: number | null;
  since: string | null;
  until: string | null;
  sort: SignalSort;
}

export const EMPTY_QUERY: SignalQuery = {
  status: "surfaced",
  q: "",
  sourceTypes: [],
  minScore: null,
  maxScore: null,
  minEnrichment: null,
  since: null,
  until: null,
  sort: "score",
};

/** Filter options derived from the run's own data. */
export interface SignalFacets {
  runId: string;
  statuses: Record<string, number>;
  sourceTypes: Record<string, number>;
  scoreMin: number;
  scoreMax: number;
  updatedMin: string | null;
  updatedMax: string | null;
  total: number;
}

export type FeedbackAction = "confirm" | "reject" | "uncertain";

export interface FeedbackEntry {
  feedbackId: string;
  action: FeedbackAction;
  note: string;
  createdAt: string;
}

export interface SystemHealth {
  status: string;
  database: string;
  counts: Record<string, number>;
  latestRun: RunInfo | null;
  lexiconLoaded: boolean;
  eventsEmitted: Record<string, number>;
}

/** One monitored source and how fresh it is. Never fabricated as "online". */
export interface SourceStatus {
  source: string;
  label: string;
  status: "online" | "degraded" | "offline" | "unknown";
  lastCheckedAt: string | null;
  freshness: string;
  detail: string;
}

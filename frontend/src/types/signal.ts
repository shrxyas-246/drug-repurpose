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
  /** Which curation stratum put this record in the working set, if curated. */
  stratum: Stratum | "";
}

/**
 * How a record earned its place in the default working set.
 *
 * The backend selects the set from three strata rather than taking the first N
 * rows, and labels each record with the one that chose it, so the mix is
 * visible in the UI instead of being asserted in a comment.
 */
export type Stratum =
  | "recent_quality"
  | "best_historical"
  | "mid_period"
  | "top_up";

export const STRATUM_LABELS: Record<Stratum, string> = {
  recent_quality: "Recent · high value",
  best_historical: "Best historical",
  mid_period: "Mid-period",
  top_up: "Ranked remainder",
};

/** The accounting behind a curated working set. */
export interface Curation {
  mode: string;
  /** How many records matched the filters before selection. */
  matched: number;
  selected: number;
  target: number;
  recentScoreFloor: number;
  strata: Record<string, number>;
  explanation: Record<string, string>;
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
  /** Present only in curated mode; null when the query asked for everything. */
  curation: Curation | null;
  /** Size of the whole corpus, independent of the current filters. */
  corpusTotal: number;
  /** Real timestamp of the last successful corpus change. Never a clock read. */
  lastSyncedAt: string | null;
  /** Changes whenever the stored corpus changes; used to detect staleness. */
  corpusVersion: string;
  count: number;
  /** Total matching the SAME filters - what makes paging possible. */
  total: number;
  limit: number;
  offset: number;
  hasMore: boolean;
  signals: Signal[];
  disclaimer: string;
}

export type SignalSort =
  | "score"
  | "score_asc"
  | "recent"
  | "oldest"
  | "first_seen"
  | "evidence"
  | "enrichment";

/** One applied domain filter: a directory category and one of its values. */
export interface AttributeFilter {
  kind: string;
  value: string;
}

/** One applied numeric floor: a scalar dimension and its minimum. */
export interface ScalarFilter {
  field: string;
  min: number;
}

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
  /** Deep domain filters, straight from the backend's filter directory. */
  attrs: AttributeFilter[];
  /** Numeric floors on score components and evidence counts. */
  scalars: ScalarFilter[];
}

export const EMPTY_QUERY: SignalQuery = {
  // The default feed is the whole corpus, curated: statuses are a navigation
  // dimension in the header, not a hidden default that hides most of the data.
  status: "all",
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

/** True when anything narrows the corpus. */
export function isNarrowed(query: SignalQuery): boolean {
  return (
    query.status !== "all" ||
    query.q.trim() !== "" ||
    query.sourceTypes.length > 0 ||
    query.attrs.length > 0 ||
    query.scalars.length > 0 ||
    query.minScore !== null ||
    query.maxScore !== null ||
    query.minEnrichment !== null ||
    query.since !== null ||
    query.until !== null
  );
}

/**
 * Which selection mode a query gets, derived rather than chosen.
 *
 * Curation exists to make the *browse* view useful: with nothing asked for,
 * "the 650 that best represent the corpus" beats "the 650 highest scoring".
 * The moment the user asks for something specific it becomes the wrong answer
 * - a search that returns a curated subset of its own matches looks exactly
 * like a reordering of what was already on screen, because the top of the
 * curated set and the top of the search are largely the same records. A
 * narrowed query therefore returns everything it matched, ranked.
 */
export function selectModeFor(query: SignalQuery): "curated" | "all" {
  return isNarrowed(query) ? "all" : "curated";
}

/**
 * One category in the filter directory.
 *
 * Categories come from the backend, which derives them from stored data, so a
 * category the corpus has no values for is simply absent rather than shown
 * empty. `options` is every value that category holds - no cap, and no counts:
 * a count is only true of one particular query, and this directory is global,
 * so a number beside a value would misdescribe the result of clicking it as
 * soon as any other filter is combined with it.
 */
export interface FacetCategory {
  id: string;
  label: string;
  group: string;
  /** Where the values come from, shown in the modal so a filter is auditable. */
  source: string;
  options: string[];
}

/** One numeric dimension the backend can apply a floor to. */
export interface FacetScalar {
  id: string;
  label: string;
  group: string;
  min: number;
  max: number;
  measured: number;
}

/** Filter options derived from the corpus's own data. */
export interface SignalFacets {
  runId: string;
  /** Statuses present in the corpus, alphabetically. Names only. */
  statuses: string[];
  sourceTypes: string[];
  scoreMin: number;
  scoreMax: number;
  updatedMin: string | null;
  updatedMax: string | null;
  total: number;
  categories: FacetCategory[];
  scalars: FacetScalar[];
  lastSyncedAt: string | null;
  corpusVersion: string;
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
  lastSyncedAt: string | null;
  corpusVersion: string;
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

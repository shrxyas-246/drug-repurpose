/**
 * Live event contracts.
 *
 * These match the backend's event bus exactly (bio_arb/events.py). The wire
 * format is a flat JSON object with a `type` discriminator, so the same
 * contract holds whether the events come from the real WebSocket or from the
 * demo-mode mock adapter.
 */

export type LiveEventType =
  | "EVIDENCE_INGESTED"
  | "ENTITY_NORMALIZED"
  | "CANDIDATE_CREATED"
  | "SIGNAL_UPDATED"
  | "SIGNAL_SURFACED"
  | "SIGNAL_SUPPRESSED"
  | "FEEDBACK_SUBMITTED"
  | "RUN_COMPLETED"
  | "CORPUS_CHANGED";

export interface BaseLiveEvent {
  type: LiveEventType;
  /** ISO timestamp stamped by the backend when the event was emitted. */
  at: string;
  [key: string]: unknown;
}

export interface EvidenceIngestedEvent extends BaseLiveEvent {
  type: "EVIDENCE_INGESTED";
  documents?: number;
  title?: string;
  injected?: boolean;
  per_source?: Record<string, number>;
}

export interface SignalSurfacedEvent extends BaseLiveEvent {
  type: "SIGNAL_SURFACED";
  signal_id: string;
  drug: string;
  disease: string;
  score: number;
}

export interface SignalSuppressedEvent extends BaseLiveEvent {
  type: "SIGNAL_SUPPRESSED";
  signal_id: string;
  drug: string;
  disease: string;
  status: string;
  reason: string;
}

/**
 * The stored corpus changed.
 *
 * Emitted by the API's corpus watcher, which is what covers a write made by
 * something other than this process - a CLI scan, a restored database. Without
 * it the frontend would keep serving a dataset that no longer exists.
 */
export interface CorpusChangedEvent extends BaseLiveEvent {
  type: "CORPUS_CHANGED";
  corpus_version: string;
  last_synced_at: string | null;
  signals: number;
}

export type LiveEvent =
  | EvidenceIngestedEvent
  | CorpusChangedEvent
  | SignalSurfacedEvent
  | SignalSuppressedEvent
  | BaseLiveEvent;

/** The lifecycle a single piece of evidence walks through. Used by the UI to
 *  show progress rather than to drive any backend behaviour. */
export const EVENT_LIFECYCLE = [
  "EVIDENCE_INGESTED",
  "ENTITY_NORMALIZED",
  "CANDIDATE_CREATED",
  "SIGNAL_SURFACED",
] as const;

export const EVENT_LABELS: Record<LiveEventType, string> = {
  EVIDENCE_INGESTED: "New evidence detected",
  ENTITY_NORMALIZED: "Entities normalised",
  CANDIDATE_CREATED: "Candidate pairs generated",
  SIGNAL_UPDATED: "Signal score updated",
  SIGNAL_SURFACED: "Signal surfaced",
  SIGNAL_SUPPRESSED: "Candidate suppressed",
  FEEDBACK_SUBMITTED: "Feedback recorded",
  RUN_COMPLETED: "Run completed",
  CORPUS_CHANGED: "Database updated",
};

export type ConnectionState = "connecting" | "open" | "closed" | "demo";

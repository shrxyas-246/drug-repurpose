import { EVENT_LABELS } from "@/types/events";
import type { TimestampedEvent } from "@/hooks/useWebSocket";
import type { ConnectionState } from "@/types/events";
import "./eventstream.css";

interface EventStreamProps {
  events: TimestampedEvent[];
  state: ConnectionState;
  limit?: number;
}

function describe(entry: TimestampedEvent): string {
  const raw = entry.event as Record<string, unknown>;
  switch (entry.event.type) {
    case "EVIDENCE_INGESTED": {
      const title = typeof raw.title === "string" ? raw.title : null;
      if (title) return title.slice(0, 72);
      const docs = typeof raw.documents === "number" ? raw.documents : 0;
      return `${docs} document(s) ingested`;
    }
    case "ENTITY_NORMALIZED": {
      const mentions = typeof raw.mentions === "number" ? raw.mentions : null;
      return mentions ? `${mentions} entity mentions resolved` : "entities resolved";
    }
    case "CANDIDATE_CREATED": {
      const pairs = typeof raw.pairs === "number" ? raw.pairs : 0;
      return `${pairs.toLocaleString()} candidate pairs`;
    }
    case "SIGNAL_SURFACED":
      return `${raw.drug ?? "?"} → ${raw.disease ?? "?"} · score ${
        typeof raw.score === "number" ? raw.score.toFixed(1) : "?"
      }`;
    case "SIGNAL_SUPPRESSED":
      return `${raw.drug ?? "?"} → ${raw.disease ?? "?"} · ${raw.reason ?? ""}`.slice(
        0,
        84,
      );
    case "FEEDBACK_SUBMITTED":
      return `${raw.action ?? "feedback"} recorded`;
    case "RUN_COMPLETED":
      return `run complete · ${raw.surfaced ?? 0} surfaced of ${
        raw.pairs_evaluated ?? 0
      } evaluated`;
    default:
      return entry.event.type;
  }
}

/**
 * The live event log.
 *
 * Entries appear only when the backend emits them. Nothing here is on a timer:
 * an empty stream means the backend is quiet, and saying so is more useful
 * than inventing traffic.
 */
export function EventStream({ events, state, limit = 12 }: EventStreamProps) {
  const visible = events.slice(0, limit);

  return (
    <div className="event-stream">
      {visible.length === 0 && (
        <p className="empty-state" style={{ padding: "var(--space-5) 0" }}>
          {state === "open"
            ? "Connected · awaiting events"
            : state === "demo"
              ? "Demo fixtures · scripted events"
              : "Stream offline"}
        </p>
      )}

      {visible.map((entry) => (
        <div key={entry.key} className="event-stream__row">
          <span className="event-stream__time">
            {entry.receivedAt.toLocaleTimeString("en-GB", { hour12: false })}
          </span>
          <span
            className={`event-stream__type event-stream__type--${entry.event.type.toLowerCase()}`}
          >
            {EVENT_LABELS[entry.event.type] ?? entry.event.type}
          </span>
          <span className="event-stream__detail">{describe(entry)}</span>
        </div>
      ))}
    </div>
  );
}

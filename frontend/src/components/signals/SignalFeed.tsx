import { SignalCard } from "./SignalCard";
import type { Signal } from "@/types/signal";
import "./signals.css";

interface SignalFeedProps {
  signals: Signal[];
  loading?: boolean;
  error?: string | null;
  /** Ids that arrived during this session, highlighted once on entry. */
  highlightIds?: Set<string>;
  emptyMessage?: string;
}

export function SignalFeed({
  signals,
  loading = false,
  error = null,
  highlightIds,
  emptyMessage = "No signals cleared the threshold in the latest run.",
}: SignalFeedProps) {
  if (loading) {
    return (
      <div className="signal-feed">
        {[0, 1, 2].map((i) => (
          <div key={i} className="signal-card">
            <span className="signal-card__index">0{i + 1}</span>
            <div className="signal-card__body">
              <div
                className="skeleton"
                style={{ height: 14, width: 180, marginBottom: 12 }}
              />
              <div
                className="skeleton"
                style={{ height: 32, width: "70%", marginBottom: 12 }}
              />
              <div className="skeleton" style={{ height: 12, width: "45%" }} />
            </div>
          </div>
        ))}
      </div>
    );
  }

  if (error) {
    return (
      <div className="notice notice--error">
        <strong>Could not load signals.</strong> {error}
        <br />
        Start the backend with <code>python -m bio_arb.cli serve</code>, or set{" "}
        <code>VITE_DEMO_MODE=true</code> to run on local fixtures.
      </div>
    );
  }

  if (!signals.length) {
    return (
      <p className="empty-state">
        {emptyMessage} — a run that surfaces nothing is a result, not a failure.
      </p>
    );
  }

  return (
    <div className="signal-feed">
      {signals.map((signal, index) => (
        <SignalCard
          key={signal.id}
          signal={signal}
          index={index}
          isNew={highlightIds?.has(signal.id)}
        />
      ))}
    </div>
  );
}

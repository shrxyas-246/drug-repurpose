import { Link } from "react-router-dom";
import { SourceChips } from "./SourceChips";
import type { Signal } from "@/types/signal";
import { STRATUM_LABELS } from "@/types/signal";
import "./signals.css";
import "./controls.css";

interface SignalCardProps {
  signal: Signal;
  index: number;
  isNew?: boolean;
}

function relativeTime(iso: string): string {
  if (!iso) return "Not available";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "Not available";
  const diffMs = Date.now() - then;
  const hours = Math.floor(diffMs / 3_600_000);
  if (hours < 1) return "moments ago";
  if (hours < 48) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 60) return `${days}d ago`;
  return new Date(iso).toISOString().slice(0, 10);
}

export function SignalCard({ signal, index, isNew = false }: SignalCardProps) {
  const suppressed = signal.status !== "surfaced";

  return (
    <article className={`signal-card${isNew ? " signal-card--new" : ""}`}>
      <span className="signal-card__index">
        {String(index + 1).padStart(2, "0")}
      </span>

      <div className="signal-card__body">
        <div className="signal-card__eyebrow">
          <span
            className={`signal-status signal-status--${
              suppressed ? "suppressed" : "surfaced"
            }`}
          >
            {suppressed ? signal.status.replace(/_/g, " ") : "Emerging repurposing signal"}
          </span>
          <SourceChips sources={signal.sourceTypes} />
          {/* Why this record is in the working set at all. Shown per card so
              the blend is checkable rather than asserted in a summary. */}
          {signal.stratum && (
            <span className="stratum-tag" title="Why this signal is in the working set">
              <span
                className={`stratum-tag__dot curation__swatch--${signal.stratum}`}
              />
              {STRATUM_LABELS[signal.stratum]}
            </span>
          )}
        </div>

        <h3 className="signal-card__title">
          {signal.drugName}
          <span className="signal-card__title-arrow">→</span>
          {signal.diseaseName}
        </h3>

        <div className="signal-card__stats">
          <div className="signal-card__stat">
            <div className="signal-card__stat-value signal-card__stat-value--accent">
              {signal.score.toFixed(1)}
            </div>
            <span className="mono">Score</span>
          </div>
          <div className="signal-card__stat">
            <div className="signal-card__stat-value">
              {signal.novelty.toFixed(0)}
            </div>
            <span className="mono">Novelty</span>
          </div>
          <div className="signal-card__stat">
            <div className="signal-card__stat-value">
              {signal.enrichment === null
                ? "—"
                : `${signal.enrichment.toFixed(1)}×`}
            </div>
            <span className="mono">Enrichment</span>
          </div>
          <div className="signal-card__stat">
            <div className="signal-card__stat-value">
              {signal.evidenceIds.length}
            </div>
            <span className="mono">Documents</span>
          </div>
          <div className="signal-card__stat">
            <div className="signal-card__stat-value">
              {relativeTime(signal.lastUpdatedAt)}
            </div>
            <span className="mono">Last updated</span>
          </div>
        </div>

        {suppressed && signal.suppressionReason && (
          <p className="signal-card__summary">
            Suppressed — {signal.suppressionReason}
          </p>
        )}
      </div>

      <div className="signal-card__action">
        <Link
          to={`/signals/${signal.id}`}
          className="button button--secondary button--sm"
        >
          Investigate →
        </Link>
      </div>
    </article>
  );
}

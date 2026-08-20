import type { Evidence } from "@/types/evidence";
import "./evidence.css";

interface EvidenceNodeProps {
  evidence: Evidence;
  active?: boolean;
  onSelect?: (id: string) => void;
}

/** One row in the evidence list. Links out to the real external record. */
export function EvidenceNode({ evidence, active = false, onSelect }: EvidenceNodeProps) {
  return (
    <article
      className="evidence-list__item"
      onMouseEnter={() => onSelect?.(evidence.id)}
      style={
        active
          ? { background: "color-mix(in srgb, var(--color-surface) 55%, transparent)" }
          : undefined
      }
    >
      <div>
        <p className="evidence-list__title">{evidence.title}</p>
        <div className="evidence-list__meta">
          <span className={`source-chip source-chip--${evidence.sourceType}`}>
            {evidence.sourceType}
          </span>
          <span className="mono">
            {evidence.publishedAt ? evidence.publishedAt.slice(0, 10) : "undated"}
          </span>
          <span className="mono">{evidence.venue || "venue not available"}</span>
          <span className="mono">{evidence.sourceId}</span>
        </div>
      </div>
      {evidence.url && (
        <a
          className="button button--ghost button--sm"
          href={evidence.url}
          target="_blank"
          rel="noreferrer noopener"
        >
          Source ↗
        </a>
      )}
    </article>
  );
}

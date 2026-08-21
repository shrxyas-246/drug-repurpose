import type { Curation, Stratum } from "@/types/signal";
import { STRATUM_LABELS } from "@/types/signal";
import "./controls.css";

interface CurationSummaryProps {
  curation: Curation | null;
  /** True when a search, status or filter is narrowing the corpus. */
  narrowed: boolean;
}

const ORDER: Stratum[] = [
  "recent_quality",
  "best_historical",
  "mid_period",
  "top_up",
];

/**
 * How the working set was chosen.
 *
 * The same rule as the funnel: a number nobody can account for is not a
 * result. This says how many records matched, how many were selected, and
 * which stratum contributed each part - so "recent + high value, best
 * historical, useful middle" is something the reader can check rather than
 * something the feed claims.
 */
export function CurationSummary({ curation, narrowed }: CurationSummaryProps) {
  if (!curation || curation.selected === 0) return null;

  const parts = ORDER.filter((name) => (curation.strata[name] ?? 0) > 0);
  if (parts.length === 0) return null;

  return (
    <div className="curation" role="note">
      <div className="curation__head">
        <span className="mono">
          Working set · {curation.selected.toLocaleString()} of{" "}
          {curation.matched.toLocaleString()}
          {narrowed ? " matching" : " evaluated"} pairs
        </span>
        <span className="mono curation__note">
          selected, not truncated
        </span>
      </div>

      <div className="curation__bar" aria-hidden="true">
        {parts.map((name) => (
          <span
            key={name}
            className={`curation__segment curation__segment--${name}`}
            style={{
              flexGrow: curation.strata[name],
            }}
          />
        ))}
      </div>

      <div className="curation__legend">
        {parts.map((name) => (
          <span
            key={name}
            className="curation__legend-item"
            title={curation.explanation[name] ?? ""}
          >
            <span className={`curation__swatch curation__swatch--${name}`} />
            {STRATUM_LABELS[name]}
            <span className="curation__legend-count">
              {curation.strata[name].toLocaleString()}
            </span>
          </span>
        ))}
      </div>
    </div>
  );
}

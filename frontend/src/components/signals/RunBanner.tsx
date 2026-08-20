import type { RunInfo } from "@/types/signal";
import "./controls.css";

/** A run frozen more than this far back is historical, not current. */
const STALE_AFTER_DAYS = 30;

interface RunBannerProps {
  run: RunInfo | null;
}

/**
 * Says plainly which run is on screen and how old it is.
 *
 * This exists because of a real incident: the stored run was a deliberately
 * time-frozen backtest with `as_of` in 2003, and nothing in the interface said
 * so, so the application appeared to be broken — "data stops at 2003" — when it
 * was faithfully displaying exactly what it had been asked to compute. A run
 * with a historical cutoff must announce itself rather than pass as live.
 */
export function RunBanner({ run }: RunBannerProps) {
  if (!run || !run.asOf) return null;

  const asOf = new Date(run.asOf);
  if (Number.isNaN(asOf.getTime())) return null;

  const ageDays = Math.floor((Date.now() - asOf.getTime()) / 86_400_000);
  if (ageDays <= STALE_AFTER_DAYS) return null;

  const years = ageDays >= 365 ? `${Math.floor(ageDays / 365)} year(s)` : null;

  return (
    <div className="run-banner" role="status">
      <span className="mono" style={{ color: "var(--color-warning)" }}>
        Historical run
      </span>
      <p className="run-banner__text">
        These signals come from a run frozen at{" "}
        <strong>{run.asOf.slice(0, 10)}</strong>
        {years ? ` — ${years} ago` : ` — ${ageDays} days ago`}. Evidence
        published after that cutoff was deliberately excluded, so this is not a
        view of current literature. Trigger a live scan to see present-day
        signals.
      </p>
    </div>
  );
}

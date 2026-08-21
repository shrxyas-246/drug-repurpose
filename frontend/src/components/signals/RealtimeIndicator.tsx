import type { LoadMode } from "@/hooks/useSignalExplorer";
import "./controls.css";

interface RealtimeIndicatorProps {
  /** What the explorer is currently doing. */
  mode: LoadMode;
  detail?: string;
}

/** What each kind of work is called, in the reader's terms. */
const LABELS: Partial<Record<LoadMode, string>> = {
  initial: "Loading signals…",
  filtering: "Requerying and reranking…",
  paginating: "Loading page…",
  realtime: "Database changed — refetching…",
};

/**
 * Sits directly above the signal cards while work is in flight.
 *
 * It names the *kind* of work rather than just spinning, because "refetching
 * after a database change" and "you changed a filter" look identical from the
 * outside and mean very different things about what is on screen.
 */
export function RealtimeIndicator({ mode, detail }: RealtimeIndicatorProps) {
  const label = LABELS[mode];
  if (!label) return null;
  return (
    <div
      className={`realtime-bar${
        mode === "realtime" ? " realtime-bar--live" : ""
      }`}
      role="status"
      aria-live="polite"
    >
      <span className="realtime-bar__spinner" aria-hidden="true" />
      <span>{label}</span>
      {mode === "realtime" && detail && (
        <span style={{ opacity: 0.75 }}>{detail}</span>
      )}
    </div>
  );
}

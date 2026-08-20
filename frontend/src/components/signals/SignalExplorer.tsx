import { useEffect, useMemo, useRef, useState } from "react";
import { SignalControls } from "./SignalControls";
import { SignalFeed } from "./SignalFeed";
import { SignalSkeleton } from "./SignalSkeleton";
import { RealtimeIndicator } from "./RealtimeIndicator";
import { Pagination } from "./Pagination";
import { useSignalExplorer } from "@/hooks/useSignalExplorer";
import type { TimestampedEvent } from "@/hooks/useWebSocket";
import type { Funnel, RunInfo } from "@/types/signal";
import "./controls.css";

interface SignalExplorerProps {
  events: TimestampedEvent[];
  /** Lets the page above show the funnel for whatever query is active. */
  onContextChange?: (context: { funnel: Funnel | null; run: RunInfo | null }) => void;
}

/**
 * The signal-card collection and everything that narrows it.
 *
 * This component owns search, filters, time range and pagination state. That
 * containment is the point: changing a page or a filter re-renders this
 * subtree only, so the evidence graph, event stream, source status and the
 * rest of the dashboard above and below it are untouched.
 */
export function SignalExplorer({ events, onContextChange }: SignalExplorerProps) {
  // A realtime event bumps this token, which the explorer hook treats as
  // "the run changed underneath you": drop the cache and refetch this page.
  const [refreshToken, setRefreshToken] = useState(0);
  const [lastEventLabel, setLastEventLabel] = useState<string>("");
  const handled = useRef<string | null>(null);

  const explorer = useSignalExplorer(refreshToken);

  // Only events that actually change stored signals should trigger a refetch.
  // ENTITY_NORMALIZED and CANDIDATE_CREATED are progress, not new state.
  const trigger = useMemo(
    () =>
      events.find(
        (entry) =>
          entry.event.type === "RUN_COMPLETED" ||
          entry.event.type === "SIGNAL_SURFACED" ||
          entry.event.type === "SIGNAL_UPDATED",
      ) ?? null,
    [events],
  );

  useEffect(() => {
    if (!trigger || handled.current === trigger.key) return;
    handled.current = trigger.key;
    const raw = trigger.event as Record<string, unknown>;
    setLastEventLabel(
      trigger.event.type === "RUN_COMPLETED"
        ? `run completed · ${raw.surfaced ?? 0} surfaced`
        : `${raw.drug ?? "signal"} → ${raw.disease ?? ""}`,
    );
    setRefreshToken((token) => token + 1);
  }, [trigger]);

  useEffect(() => {
    onContextChange?.({ funnel: explorer.funnel, run: explorer.run });
  }, [explorer.funnel, explorer.run, onContextChange]);

  const busy = explorer.mode !== "idle";
  // An initial load has nothing to show; the others have stale-but-valid rows,
  // which are better company than an empty column.
  const showSkeleton =
    explorer.mode === "initial" ||
    explorer.mode === "filtering" ||
    (explorer.mode === "paginating" && explorer.signals.length === 0);

  return (
    <div>
      <SignalControls
        query={explorer.query}
        facets={explorer.facets}
        total={explorer.total}
        onChange={explorer.setQuery}
        onReset={explorer.resetQuery}
      />

      <RealtimeIndicator
        active={explorer.mode === "realtime"}
        detail={lastEventLabel}
      />

      <div
        aria-busy={busy}
        style={{
          // Keep stale rows readable but visibly inert while they are replaced.
          opacity: explorer.mode === "paginating" || explorer.mode === "realtime" ? 0.55 : 1,
          transition: "opacity var(--transition-fast)",
        }}
      >
        {showSkeleton ? (
          <SignalSkeleton rows={5} />
        ) : (
          <SignalFeed
            signals={explorer.signals}
            loading={false}
            error={explorer.error}
            emptyMessage={
              explorer.query.q || explorer.query.sourceTypes.length
                ? "No signals match these filters."
                : "No signals cleared the threshold in the latest run."
            }
          />
        )}
      </div>

      <Pagination
        page={explorer.page}
        pageCount={explorer.pageCount}
        total={explorer.total}
        pageSize={explorer.pageSize}
        hasNext={explorer.hasNext}
        hasPrevious={explorer.hasPrevious}
        onNext={explorer.goNext}
        onPrevious={explorer.goPrevious}
        onGoTo={explorer.goToPage}
        cached={explorer.cachedPages()}
      />
    </div>
  );
}

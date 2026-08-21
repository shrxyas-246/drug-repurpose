import { useEffect, useMemo, useRef, useState } from "react";
import { SignalControls } from "./SignalControls";
import { SignalFeed } from "./SignalFeed";
import { SignalSkeleton } from "./SignalSkeleton";
import { RealtimeIndicator } from "./RealtimeIndicator";
import { CurationSummary } from "./CurationSummary";
import { Pagination } from "./Pagination";
import { useSignalExplorer } from "@/hooks/useSignalExplorer";
import type { TimestampedEvent } from "@/hooks/useWebSocket";
import { isNarrowed } from "@/types/signal";
import type { Funnel, RunInfo } from "@/types/signal";
import "./controls.css";

interface SignalExplorerProps {
  events: TimestampedEvent[];
  /** Lets the page above show the funnel for whatever query is active. */
  onContextChange?: (context: { funnel: Funnel | null; run: RunInfo | null }) => void;
}

/** Events that mean stored signals changed, so the current page is stale. */
const REFRESH_EVENTS = new Set([
  "RUN_COMPLETED",
  "SIGNAL_SURFACED",
  "SIGNAL_UPDATED",
  // Emitted by the API's corpus watcher, which is what covers a database
  // change made by a writer outside this process.
  "CORPUS_CHANGED",
]);

/**
 * The signal-card collection and everything that narrows it.
 *
 * This component owns status, search, filters, time range and pagination
 * state. That containment is the point: changing any of them re-renders this
 * subtree only, so the evidence graph, event stream, source status and the
 * rest of the dashboard above and below it are untouched.
 *
 * Every one of those controls is a query change, and every query change is a
 * backend request through one path in `useSignalExplorer`. There is no branch
 * that filters the array already in the browser.
 */
export function SignalExplorer({ events, onContextChange }: SignalExplorerProps) {
  // A realtime event bumps this token, which the explorer hook treats as
  // "the corpus changed underneath you": drop the cache and refetch this page.
  const [refreshToken, setRefreshToken] = useState(0);
  const [lastEventLabel, setLastEventLabel] = useState<string>("");
  const handled = useRef<string | null>(null);

  const explorer = useSignalExplorer(refreshToken);

  // Only events that actually change stored signals should trigger a refetch.
  // ENTITY_NORMALIZED and CANDIDATE_CREATED are progress, not new state.
  const trigger = useMemo(
    () => events.find((entry) => REFRESH_EVENTS.has(entry.event.type)) ?? null,
    [events],
  );

  useEffect(() => {
    if (!trigger || handled.current === trigger.key) return;
    handled.current = trigger.key;
    const raw = trigger.event as Record<string, unknown>;
    setLastEventLabel(
      trigger.event.type === "RUN_COMPLETED"
        ? `run completed · ${raw.surfaced ?? 0} surfaced`
        : trigger.event.type === "CORPUS_CHANGED"
          ? `database changed · ${Number(raw.signals ?? 0).toLocaleString()} signals`
          : `${raw.drug ?? "signal"} → ${raw.disease ?? ""}`,
    );
    setRefreshToken((token) => token + 1);
  }, [trigger]);

  useEffect(() => {
    onContextChange?.({ funnel: explorer.funnel, run: explorer.run });
  }, [explorer.funnel, explorer.run, onContextChange]);

  const busy = explorer.mode !== "idle";
  // Any load at all draws skeletons. Leaving the previous result set on screen
  // while a new one is computed is exactly the "stale rows presented as
  // current" failure, and blanking the column is worse - the cards below jump
  // up and back. Skeletons keep the card grid's geometry through every
  // in-between state, including the short ones.
  const showSkeleton = busy;

  return (
    <div>
      <SignalControls
        query={explorer.query}
        facets={explorer.facets}
        total={explorer.total}
        corpusTotal={explorer.corpusTotal}
        onChange={explorer.setQuery}
        onReset={explorer.resetQuery}
      />

      <RealtimeIndicator
        mode={explorer.mode}
        detail={lastEventLabel}
      />

      <CurationSummary
        curation={explorer.curation}
        narrowed={isNarrowed(explorer.query)}
      />

      <div aria-busy={busy}>
        {showSkeleton ? (
          <SignalSkeleton rows={6} />
        ) : (
          <SignalFeed
            signals={explorer.signals}
            loading={false}
            error={explorer.error}
            emptyMessage={
              isNarrowed(explorer.query)
                ? "No signals match this query."
                : "No signals have been evaluated yet."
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

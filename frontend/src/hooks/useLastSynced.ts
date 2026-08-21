import { useEffect, useState } from "react";
import { fetchHealth } from "@/services/signals";
import { eventStream } from "@/services/websocket";

/** Events that mean the stored corpus may have changed. */
const SYNC_EVENTS = new Set(["RUN_COMPLETED", "CORPUS_CHANGED"]);

/** Slow safety net for the case where the socket is down entirely. */
const POLL_MS = 60_000;

export interface SyncState {
  /** ISO timestamp of the last successful corpus change, or null if none. */
  lastSyncedAt: string | null;
  /** Token that changes when the corpus changes; used to detect staleness. */
  corpusVersion: string;
  /** True while a check is in flight, so the navbar can say "syncing". */
  checking: boolean;
  /** Set when the last check failed. A failed check never moves the time. */
  error: string | null;
}

/**
 * The real sync state of the backend.
 *
 * The value is a *stored fact* - the creation time of the newest run - fetched
 * from /health, never a reading of the browser clock. That distinction is the
 * whole point of the indicator: if a refresh fails, the timestamp stays where
 * it was and an error is reported, rather than the UI claiming a sync that did
 * not happen.
 *
 * It refreshes when the event stream reports a run completing or the corpus
 * changing, and on a slow interval as a fallback for a dead socket.
 */
export function useLastSynced(): SyncState {
  const [state, setState] = useState<SyncState>({
    lastSyncedAt: null,
    corpusVersion: "",
    checking: true,
    error: null,
  });

  useEffect(() => {
    let cancelled = false;

    const check = async () => {
      setState((prev) => ({ ...prev, checking: true }));
      try {
        const health = await fetchHealth();
        if (cancelled) return;
        setState({
          lastSyncedAt: health.lastSyncedAt,
          corpusVersion: health.corpusVersion,
          checking: false,
          error: null,
        });
      } catch (error) {
        if (cancelled) return;
        // Keep the previous timestamp: it is still the last time we *know* a
        // sync succeeded. Only the error is new.
        setState((prev) => ({
          ...prev,
          checking: false,
          error: error instanceof Error ? error.message : "sync check failed",
        }));
      }
    };

    void check();
    eventStream.start();
    const off = eventStream.onEvent((event) => {
      if (SYNC_EVENTS.has(event.type)) void check();
    });
    const timer = window.setInterval(check, POLL_MS);

    return () => {
      cancelled = true;
      off();
      window.clearInterval(timer);
    };
  }, []);

  return state;
}

/**
 * Format a sync timestamp the way the rest of the app writes dates: 24-hour
 * clock, en-GB ordering, in the viewer's own timezone.
 */
export function formatSynced(iso: string | null): string {
  if (!iso) return "never";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "unknown";
  return `${date.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  })} · ${date.toLocaleTimeString("en-GB", { hour12: false })}`;
}

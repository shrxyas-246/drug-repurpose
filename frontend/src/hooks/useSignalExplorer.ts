import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  fetchFacets,
  fetchSignalPage,
  signalQueryKey,
} from "@/services/signals";
import type {
  AttributeFilter,
  Curation,
  Funnel,
  RunInfo,
  ScalarFilter,
  Signal,
  SignalFacets,
  SignalQuery,
} from "@/types/signal";
import { EMPTY_QUERY } from "@/types/signal";

export const PAGE_SIZE = 50;

/**
 * What kind of work is in flight.
 *
 * These are kept distinct because they demand different UI. An initial load
 * has nothing to show yet; a realtime refresh has stale-but-valid rows on
 * screen and should say so rather than blanking them; paginating is neither.
 */
export type LoadMode = "idle" | "initial" | "paginating" | "filtering" | "realtime";

interface CacheEntry {
  signals: Signal[];
  total: number;
  funnel: Funnel | null;
  run: RunInfo | null;
  curation: Curation | null;
  corpusTotal: number;
  lastSyncedAt: string | null;
  corpusVersion: string;
}

interface ExplorerState extends CacheEntry {
  mode: LoadMode;
  error: string | null;
}

const INITIAL: ExplorerState = {
  signals: [],
  total: 0,
  funnel: null,
  run: null,
  curation: null,
  corpusTotal: 0,
  lastSyncedAt: null,
  corpusVersion: "",
  mode: "initial",
  error: null,
};

/**
 * Owns everything about the signal-card collection: query, page, cache.
 *
 * Deliberately one hook rather than several pieces of component state. Search,
 * status, filters, time range and pagination have to be applied together and
 * in a fixed order (narrow, then select, then page), so they share a single
 * source of truth and a single request path. Every one of them changes
 * `query`, and every change to `query` is a backend request - there is no
 * path in this hook that narrows an already-loaded array.
 *
 * Caching keeps pages of the *current* query resident so stepping back and
 * forth between adjacent pages is instant and costs no request. It is bounded
 * on purpose, and any corpus change drops it entirely.
 */
export function useSignalExplorer(refreshToken = 0) {
  const [query, setQueryState] = useState<SignalQuery>(EMPTY_QUERY);
  const [offset, setOffset] = useState(0);
  const [state, setState] = useState<ExplorerState>(INITIAL);
  const [facets, setFacets] = useState<SignalFacets | null>(null);

  const cache = useRef(new Map<string, CacheEntry>());
  // Monotonic request id. A response whose id is older than the newest request
  // is dropped: without this, a slow filter-A response can land after filter-B
  // and silently replace it.
  const sequence = useRef(0);
  const inFlight = useRef<AbortController | null>(null);
  const previousKey = useRef(signalQueryKey(EMPTY_QUERY));

  const queryKey = useMemo(() => signalQueryKey(query), [query]);
  const cacheKeyFor = useCallback((key: string, at: number) => `${key}@${at}`, []);

  /** Fetch without touching state - used for prefetching neighbours. */
  const warm = useCallback(
    async (key: string, at: number) => {
      if (at < 0) return;
      const cacheKey = cacheKeyFor(key, at);
      if (cache.current.has(cacheKey)) return;
      try {
        const page = await fetchSignalPage(query, PAGE_SIZE, at);
        cache.current.set(cacheKey, {
          signals: page.signals,
          total: page.total,
          funnel: page.funnel,
          run: page.run,
          curation: page.curation,
          corpusTotal: page.corpusTotal,
          lastSyncedAt: page.lastSyncedAt,
          corpusVersion: page.corpusVersion,
        });
      } catch {
        /* a failed prefetch is invisible by design; the real load will retry */
      }
    },
    [query, cacheKeyFor],
  );

  const load = useCallback(
    async (at: number, mode: LoadMode, useCache = true) => {
      const key = queryKey;
      const cacheKey = cacheKeyFor(key, at);

      if (useCache && cache.current.has(cacheKey)) {
        const hit = cache.current.get(cacheKey)!;
        setState({ ...hit, mode: "idle", error: null });
        return;
      }

      const id = ++sequence.current;
      inFlight.current?.abort();
      const controller = new AbortController();
      inFlight.current = controller;

      setState((prev) => ({ ...prev, mode, error: null }));

      try {
        const page = await fetchSignalPage(query, PAGE_SIZE, at, controller.signal);
        if (id !== sequence.current) return;      // a newer request won
        const entry: CacheEntry = {
          signals: page.signals,
          total: page.total,
          funnel: page.funnel,
          run: page.run,
          curation: page.curation,
          corpusTotal: page.corpusTotal,
          lastSyncedAt: page.lastSyncedAt,
          corpusVersion: page.corpusVersion,
        };
        // A response that reports a different corpus than the cached pages
        // were fetched against invalidates them: they describe a world that no
        // longer exists.
        const known = [...cache.current.values()][0];
        if (known && known.corpusVersion !== entry.corpusVersion) {
          cache.current.clear();
        }
        cache.current.set(cacheKey, entry);
        setState({ ...entry, mode: "idle", error: null });
      } catch (error) {
        if (controller.signal.aborted || id !== sequence.current) return;
        setState((prev) => ({
          ...prev,
          mode: "idle",
          error: error instanceof Error ? error.message : "Unable to load signals",
        }));
      }
    },
    [query, queryKey, cacheKeyFor],
  );

  // Query changes reset to the first page; page changes keep the query.
  useEffect(() => {
    const queryChanged = previousKey.current !== queryKey;
    previousKey.current = queryKey;

    if (queryChanged) {
      // A different query invalidates nothing in cache - old pages stay valid
      // under their own key - but the view must return to page one, because
      // offset 400 of a filtered set usually does not exist.
      setOffset(0);
      void load(0, "filtering");
      return;
    }
    void load(offset, state.signals.length ? "paginating" : "initial");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [queryKey, offset]);

  // Prefetch the neighbours once the current page has settled.
  useEffect(() => {
    if (state.mode !== "idle" || state.error) return;
    const next = offset + PAGE_SIZE;
    const prev = offset - PAGE_SIZE;
    if (next < state.total) void warm(queryKey, next);
    if (prev >= 0) void warm(queryKey, prev);
  }, [state.mode, state.total, state.error, offset, queryKey, warm]);

  // A realtime event invalidates every cached page: the corpus changed
  // underneath us, so previously fetched pages describe a stale world.
  useEffect(() => {
    if (refreshToken === 0) return;
    cache.current.clear();
    void load(offset, "realtime", false);
    void fetchFacets().then(setFacets);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshToken]);

  useEffect(() => {
    void fetchFacets().then(setFacets);
  }, []);

  useEffect(() => () => inFlight.current?.abort(), []);

  const setQuery = useCallback((patch: Partial<SignalQuery>) => {
    setQueryState((prev) => ({ ...prev, ...patch }));
  }, []);

  const resetQuery = useCallback(() => setQueryState(EMPTY_QUERY), []);

  /** Add or remove one domain filter without disturbing the rest. */
  const toggleAttr = useCallback((attr: AttributeFilter) => {
    setQueryState((prev) => {
      const present = prev.attrs.some(
        (a) => a.kind === attr.kind && a.value === attr.value,
      );
      return {
        ...prev,
        attrs: present
          ? prev.attrs.filter(
              (a) => !(a.kind === attr.kind && a.value === attr.value),
            )
          : [...prev.attrs, attr],
      };
    });
  }, []);

  /** Set or clear one numeric floor. `null` removes it entirely. */
  const setScalar = useCallback((field: string, min: number | null) => {
    setQueryState((prev) => {
      const rest = prev.scalars.filter((s) => s.field !== field);
      return {
        ...prev,
        scalars: min === null ? rest : [...rest, { field, min } as ScalarFilter],
      };
    });
  }, []);

  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const pageCount = Math.max(1, Math.ceil(state.total / PAGE_SIZE));

  return {
    ...state,
    query,
    setQuery,
    resetQuery,
    toggleAttr,
    setScalar,
    facets,
    offset,
    page,
    pageCount,
    pageSize: PAGE_SIZE,
    hasNext: offset + PAGE_SIZE < state.total,
    hasPrevious: offset > 0,
    goNext: () => setOffset((o) => o + PAGE_SIZE),
    goPrevious: () => setOffset((o) => Math.max(0, o - PAGE_SIZE)),
    goToPage: (target: number) => setOffset(Math.max(0, (target - 1) * PAGE_SIZE)),
    reload: () => {
      cache.current.clear();
      void load(offset, "realtime", false);
    },
    /** How many pages are resident right now - shown in the pager. */
    cachedPages: () =>
      [...cache.current.keys()].filter((k) => k.startsWith(`${queryKey}@`)).length,
  };
}

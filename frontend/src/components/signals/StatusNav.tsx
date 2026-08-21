import { useMemo } from "react";
import type { SignalFacets, SignalQuery } from "@/types/signal";
import "./controls.css";

interface StatusNavProps {
  query: SignalQuery;
  facets: SignalFacets | null;
  onChange: (patch: Partial<SignalQuery>) => void;
}

/**
 * Status lives in the header, not in the filter modal.
 *
 * It is the dimension people move along constantly - "show me what surfaced",
 * "show me what the known-indication filter killed" - so burying it two clicks
 * deep beside MeSH terms was the wrong shape. Everything else in the directory
 * is a refinement; this is navigation.
 *
 * Each view is a *query patch*, so clicking one goes through exactly the same
 * path as a search or a filter: new query -> new backend request -> skeleton ->
 * replaced cards. Nothing here hides rows that are already loaded.
 */

/** Human names for the pipeline's own status vocabulary. */
export const STATUS_LABELS: Record<string, string> = {
  surfaced: "Surfaced",
  candidate: "Candidate",
  suppressed_known: "Known indication",
  suppressed_diversity: "Single source",
  suppressed_enrichment: "Not enriched",
  suppressed_score: "Below threshold",
};

/** Score at or above which a signal is called high value in the header nav. */
const HIGH_VALUE_FLOOR = 60;

/** Days back that "Active" looks over, applied to last_updated_at. */
const ACTIVE_WINDOW_DAYS = 180;

function daysAgo(days: number): string {
  const date = new Date();
  date.setDate(date.getDate() - days);
  return date.toISOString().slice(0, 10);
}

interface View {
  id: string;
  label: string;
  patch: Partial<SignalQuery>;
  isActive: (q: SignalQuery) => boolean;
  title: string;
}

export function StatusNav({ query, facets, onChange }: StatusNavProps) {
  const views = useMemo<View[]>(() => {
    const statuses = facets?.statuses ?? [];
    const scoreFloor = (q: SignalQuery) =>
      q.scalars.find((s) => s.field === "score")?.min ?? null;

    const base: View[] = [
      {
        id: "all",
        label: "All",
        title: "Every evaluated pair in the corpus, curated into a working set",
        patch: { status: "all", scalars: [], since: null },
        isActive: (q) =>
          q.status === "all" && scoreFloor(q) === null && q.since === null,
      },
      {
        id: "surfaced",
        label: "Surfaced",
        title: "Cleared every gate and the score threshold",
        patch: { status: "surfaced", scalars: [], since: null },
        isActive: (q) => q.status === "surfaced",
      },
      {
        id: "high",
        label: "High value",
        title: `Score of ${HIGH_VALUE_FLOOR} or more, whatever gate it stopped at`,
        patch: {
          status: "all",
          scalars: [{ field: "score", min: HIGH_VALUE_FLOOR }],
          since: null,
        },
        isActive: (q) => q.status === "all" && scoreFloor(q) === HIGH_VALUE_FLOOR,
      },
      {
        id: "active",
        label: "Active",
        title: `Evidence moved in the last ${ACTIVE_WINDOW_DAYS} days`,
        patch: {
          status: "all",
          scalars: [],
          since: daysAgo(ACTIVE_WINDOW_DAYS),
          sort: "recent",
        },
        isActive: (q) => q.status === "all" && q.since !== null,
      },
    ];

    // The suppressed statuses come from the facets, so the header can never
    // offer a status the corpus does not contain.
    const suppressed = statuses
      .filter((status) => status !== "surfaced")
      .map((status): View => ({
        id: status,
        label: STATUS_LABELS[status] ?? status.replace(/_/g, " "),
        title: `Stopped by the ${STATUS_LABELS[status] ?? status} gate`,
        patch: { status, scalars: [], since: null },
        isActive: (q) => q.status === status,
      }));

    return [...base, ...suppressed];
  }, [facets]);

  // The status list itself comes from the backend, so until the directory
  // arrives there is nothing honest to draw. Placeholder pills hold the row's
  // height rather than letting the controls jump when it lands.
  if (!facets) {
    return (
      <nav className="status-nav" aria-label="Signal status" aria-busy="true">
        {[64, 82, 96, 72, 120, 104].map((width, i) => (
          <span
            key={i}
            className="skeleton status-nav__skeleton"
            style={{ width }}
          />
        ))}
      </nav>
    );
  }

  return (
    <nav className="status-nav" aria-label="Signal status">
      {views.map((view) => {
        const active = view.isActive(query);
        return (
          <button
            key={view.id}
            type="button"
            title={view.title}
            aria-pressed={active}
            className={`status-nav__item${
              active ? " status-nav__item--active" : ""
            }`}
            onClick={() => onChange(view.patch)}
          >
            {view.label}
          </button>
        );
      })}
    </nav>
  );
}

import { useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/Button";
import { FilterModal } from "./FilterModal";
import type { SignalFacets, SignalQuery, SignalSort } from "@/types/signal";
import "./controls.css";

interface SignalControlsProps {
  query: SignalQuery;
  facets: SignalFacets | null;
  total: number;
  onChange: (patch: Partial<SignalQuery>) => void;
  onReset: () => void;
}

/**
 * Time ranges are relative to now and map onto `since`, which the backend
 * compares against last_updated_at. "All" is null rather than a very old date,
 * so the range can never quietly exclude a record with an odd timestamp.
 */
const RANGES: Array<{ label: string; days: number | null }> = [
  { label: "All", days: null },
  { label: "5 years", days: 1825 },
  { label: "1 year", days: 365 },
  { label: "6 months", days: 182 },
  { label: "3 months", days: 91 },
  { label: "1 month", days: 30 },
  { label: "7 days", days: 7 },
];

const SORTS: Array<{ value: SignalSort; label: string }> = [
  { value: "score", label: "Score ↓" },
  { value: "score_asc", label: "Score ↑" },
  { value: "recent", label: "Newest" },
  { value: "oldest", label: "Oldest" },
];

function sinceFor(days: number | null): string | null {
  if (days === null) return null;
  const date = new Date();
  date.setDate(date.getDate() - days);
  return date.toISOString().slice(0, 10);
}

export function SignalControls({
  query,
  facets,
  total,
  onChange,
  onReset,
}: SignalControlsProps) {
  const [text, setText] = useState(query.q);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [rangeIndex, setRangeIndex] = useState(0);

  // Debounce the search box. Typing must not fire a request per keystroke, but
  // the field itself has to stay responsive, so local text and committed query
  // are separate pieces of state.
  useEffect(() => {
    if (text === query.q) return undefined;
    const timer = window.setTimeout(() => onChange({ q: text }), 300);
    return () => window.clearTimeout(timer);
  }, [text, query.q, onChange]);

  // Keep the box in step when the query is reset from elsewhere.
  useEffect(() => {
    setText((current) => (query.q === "" && current !== "" ? "" : current));
  }, [query.q]);

  const activeFilters = useMemo(() => {
    const chips: Array<{ key: string; label: string; clear: Partial<SignalQuery> }> = [];
    if (query.status !== "surfaced") {
      chips.push({
        key: "status",
        label: `status: ${query.status.replace(/_/g, " ")}`,
        clear: { status: "surfaced" },
      });
    }
    query.sourceTypes.forEach((source) =>
      chips.push({
        key: `source-${source}`,
        label: `source: ${source}`,
        clear: {
          sourceTypes: query.sourceTypes.filter((s) => s !== source),
        },
      }),
    );
    if (query.minScore !== null) {
      chips.push({
        key: "minScore",
        label: `score ≥ ${query.minScore}`,
        clear: { minScore: null },
      });
    }
    if (query.minEnrichment !== null) {
      chips.push({
        key: "minEnrichment",
        label: `enrichment ≥ ${query.minEnrichment}×`,
        clear: { minEnrichment: null },
      });
    }
    if (query.since) {
      chips.push({
        key: "since",
        label: `since ${query.since}`,
        clear: { since: null },
      });
    }
    return chips;
  }, [query]);

  return (
    <>
      <div className="controls">
        <div className="controls__search">
          <span className="controls__search-icon" aria-hidden="true">
            ⌕
          </span>
          <input
            className="controls__search-input"
            type="search"
            value={text}
            placeholder="Search drug or disease…"
            aria-label="Search signals by drug or disease"
            onChange={(event) => setText(event.target.value)}
          />
          {text && (
            <button
              type="button"
              className="controls__search-clear"
              aria-label="Clear search"
              onClick={() => {
                setText("");
                onChange({ q: "" });
              }}
            >
              ✕
            </button>
          )}
        </div>

        <div className="time-range">
          <span className="mono">Range</span>
          <input
            className="time-range__input"
            type="range"
            min={0}
            max={RANGES.length - 1}
            step={1}
            value={rangeIndex}
            aria-label="Time range for signal activity"
            aria-valuetext={RANGES[rangeIndex].label}
            onChange={(event) => {
              const index = Number(event.target.value);
              setRangeIndex(index);
              onChange({ since: sinceFor(RANGES[index].days) });
            }}
          />
          <span className="time-range__value">{RANGES[rangeIndex].label}</span>
        </div>

        <Button
          size="sm"
          variant="secondary"
          onClick={() => setFiltersOpen(true)}
          aria-haspopup="dialog"
        >
          Filters
          {activeFilters.length > 0 && (
            <span className="controls__badge">{activeFilters.length}</span>
          )}
        </Button>

        <select
          className="controls__select"
          value={query.sort}
          aria-label="Sort signals"
          onChange={(event) =>
            onChange({ sort: event.target.value as SignalSort })
          }
        >
          {SORTS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>

        <span className="controls__count">
          {total.toLocaleString()} matching
        </span>
      </div>

      {activeFilters.length > 0 && (
        <div className="active-filters">
          {activeFilters.map((chip) => (
            <span key={chip.key} className="chip">
              {chip.label}
              <button
                type="button"
                className="chip__remove"
                aria-label={`Remove filter ${chip.label}`}
                onClick={() => onChange(chip.clear)}
              >
                ✕
              </button>
            </span>
          ))}
          <button
            type="button"
            className="chip__remove"
            style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)" }}
            onClick={() => {
              setText("");
              setRangeIndex(0);
              onReset();
            }}
          >
            clear all
          </button>
        </div>
      )}

      <FilterModal
        open={filtersOpen}
        query={query}
        facets={facets}
        onApply={onChange}
        onReset={() => {
          setText("");
          setRangeIndex(0);
          onReset();
        }}
        onClose={() => setFiltersOpen(false)}
      />
    </>
  );
}

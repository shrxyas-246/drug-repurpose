import { useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/Button";
import type { SignalFacets, SignalQuery } from "@/types/signal";
import "./controls.css";

interface FilterModalProps {
  open: boolean;
  query: SignalQuery;
  facets: SignalFacets | null;
  onApply: (patch: Partial<SignalQuery>) => void;
  onReset: () => void;
  onClose: () => void;
}

type CategoryId = "status" | "source" | "score" | "enrichment";

const CATEGORIES: Array<{ id: CategoryId; label: string }> = [
  { id: "status", label: "Status" },
  { id: "source", label: "Source type" },
  { id: "score", label: "Score" },
  { id: "enrichment", label: "Enrichment" },
];

const STATUS_LABELS: Record<string, string> = {
  surfaced: "Surfaced",
  suppressed_known: "Known relationship",
  suppressed_diversity: "Insufficient source diversity",
  suppressed_enrichment: "Not enriched over chance",
  suppressed_score: "Below score threshold",
  candidate: "Candidate",
};

/**
 * Filter dialog.
 *
 * Every option is built from `facets`, which the backend derives from the data
 * actually stored for the current run. That is the point: the modal cannot
 * offer a filter the backend has no way to honour, and the counts beside each
 * option are the real counts.
 *
 * Edits are staged locally and committed on Apply, so a half-built filter set
 * never causes a fetch, and Cancel genuinely cancels.
 */
export function FilterModal({
  open,
  query,
  facets,
  onApply,
  onReset,
  onClose,
}: FilterModalProps) {
  const [category, setCategory] = useState<CategoryId>("status");
  const [draft, setDraft] = useState<SignalQuery>(query);

  // Re-seed the draft whenever the dialog opens, so it always reflects what is
  // actually applied rather than an abandoned edit from last time.
  useEffect(() => {
    if (open) setDraft(query);
  }, [open, query]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const activeCount = useMemo(() => {
    let n = 0;
    if (draft.status !== "surfaced") n += 1;
    n += draft.sourceTypes.length;
    if (draft.minScore !== null) n += 1;
    if (draft.minEnrichment !== null) n += 1;
    return n;
  }, [draft]);

  if (!open) return null;

  const toggleSource = (source: string) =>
    setDraft((prev) => ({
      ...prev,
      sourceTypes: prev.sourceTypes.includes(source)
        ? prev.sourceTypes.filter((s) => s !== source)
        : [...prev.sourceTypes, source],
    }));

  const statuses = facets?.statuses ?? {};
  const sources = facets?.sourceTypes ?? {};

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Filter signals"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="modal">
        <div className="modal__head">
          <h2 className="modal__title">Filter signals</h2>
          <span className="mono">
            {activeCount} active {activeCount === 1 ? "filter" : "filters"}
          </span>
        </div>

        <div className="modal__body">
          <nav className="modal__categories" aria-label="Filter categories">
            {CATEGORIES.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`modal__category${
                  category === item.id ? " modal__category--active" : ""
                }`}
                onClick={() => setCategory(item.id)}
                aria-current={category === item.id}
              >
                {item.label}
              </button>
            ))}
          </nav>

          <div className="modal__options">
            {category === "status" && (
              <>
                <p className="mono" style={{ marginBottom: "var(--space-4)" }}>
                  A signal has exactly one status — the gate that stopped it, or
                  surfaced.
                </p>
                {["all", ...Object.keys(statuses)].map((status) => (
                  <button
                    key={status}
                    type="button"
                    className="modal__option"
                    onClick={() => setDraft((p) => ({ ...p, status }))}
                  >
                    <span
                      className={`modal__option-mark${
                        draft.status === status ? " modal__option-mark--on" : ""
                      }`}
                    >
                      {draft.status === status ? "●" : ""}
                    </span>
                    <span style={{ flex: 1 }}>
                      {status === "all"
                        ? "All statuses"
                        : (STATUS_LABELS[status] ?? status)}
                    </span>
                    <span className="modal__option-count">
                      {status === "all"
                        ? (facets?.total ?? 0)
                        : (statuses[status] ?? 0)}
                    </span>
                  </button>
                ))}
              </>
            )}

            {category === "source" && (
              <>
                <p className="mono" style={{ marginBottom: "var(--space-4)" }}>
                  A signal must carry every source type selected.
                </p>
                {Object.keys(sources).length === 0 && (
                  <p className="empty-state">No source data in this run</p>
                )}
                {Object.entries(sources).map(([source, count]) => (
                  <button
                    key={source}
                    type="button"
                    className="modal__option"
                    onClick={() => toggleSource(source)}
                  >
                    <span
                      className={`modal__option-mark${
                        draft.sourceTypes.includes(source)
                          ? " modal__option-mark--on"
                          : ""
                      }`}
                    >
                      {draft.sourceTypes.includes(source) ? "✓" : ""}
                    </span>
                    <span style={{ flex: 1 }}>{source}</span>
                    <span className="modal__option-count">{count}</span>
                  </button>
                ))}
              </>
            )}

            {category === "score" && (
              <div className="modal__range">
                <label style={{ flex: 1 }}>
                  <span className="mono">
                    Minimum score: {draft.minScore ?? 0}
                  </span>
                  <input
                    className="time-range__input"
                    style={{ width: "100%", marginTop: "var(--space-3)" }}
                    type="range"
                    min={0}
                    max={100}
                    step={1}
                    value={draft.minScore ?? 0}
                    onChange={(e) =>
                      setDraft((p) => ({
                        ...p,
                        minScore: Number(e.target.value) || null,
                      }))
                    }
                  />
                  <span className="mono">
                    Run range: {(facets?.scoreMin ?? 0).toFixed(1)} –{" "}
                    {(facets?.scoreMax ?? 100).toFixed(1)}
                  </span>
                </label>
              </div>
            )}

            {category === "enrichment" && (
              <div className="modal__range">
                <label style={{ flex: 1 }}>
                  <span className="mono">
                    Minimum enrichment: {draft.minEnrichment ?? 0}×
                  </span>
                  <input
                    className="time-range__input"
                    style={{ width: "100%", marginTop: "var(--space-3)" }}
                    type="range"
                    min={0}
                    max={200}
                    step={5}
                    value={draft.minEnrichment ?? 0}
                    onChange={(e) =>
                      setDraft((p) => ({
                        ...p,
                        minEnrichment: Number(e.target.value) || null,
                      }))
                    }
                  />
                  <p className="mono" style={{ marginTop: "var(--space-3)" }}>
                    Pairs never tested for enrichment are excluded when a floor
                    is set, rather than counted as zero.
                  </p>
                </label>
              </div>
            )}
          </div>
        </div>

        <div className="modal__foot">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              onReset();
              onClose();
            }}
          >
            Reset all
          </Button>
          <div style={{ display: "flex", gap: "var(--space-3)" }}>
            <Button variant="ghost" size="sm" onClick={onClose}>
              Cancel
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={() => {
                onApply(draft);
                onClose();
              }}
            >
              Apply filters
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

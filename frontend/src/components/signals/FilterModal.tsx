import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import type {
  FacetCategory,
  FacetScalar,
  SignalFacets,
  SignalQuery,
} from "@/types/signal";
import "./controls.css";

interface FilterModalProps {
  open: boolean;
  query: SignalQuery;
  facets: SignalFacets | null;
  onApply: (patch: Partial<SignalQuery>) => void;
  onReset: () => void;
  onClose: () => void;
}

/**
 * The filter directory.
 *
 * Categories and their values come from `facets`, which the backend derives
 * from what is actually stored, so the modal cannot offer a filter the backend
 * has no way to honour, and a category the corpus has no values for simply
 * does not appear.
 *
 * There are deliberately no counts. A count is only true of one specific
 * query, and this directory is global: a number beside a gene reads as the
 * size of the result you are about to get, which stops being true the moment
 * it is combined with anything else. Clicking a value issues the request, and
 * that request's own total is the honest number. It also means every value is
 * offered, including ones that return nothing under the current combination -
 * an empty result is a real answer about the corpus, not a broken filter.
 *
 * Two panes rather than one long list: a category rail on the left, that
 * category's values on the right, because a flat list of a thousand MeSH terms
 * is not a filter anyone can use.
 *
 * Edits are staged locally and committed on Apply, so a half-built filter set
 * never causes a fetch and Cancel genuinely cancels.
 */
export function FilterModal({
  open,
  query,
  facets,
  onApply,
  onReset,
  onClose,
}: FilterModalProps) {
  const [category, setCategory] = useState<string>("");
  const [draft, setDraft] = useState<SignalQuery>(query);
  const [search, setSearch] = useState("");
  const searchRef = useRef<HTMLInputElement>(null);

  // Re-seed the draft whenever the dialog opens, so it always reflects what is
  // actually applied rather than an abandoned edit from last time.
  useEffect(() => {
    if (open) {
      setDraft(query);
      setSearch("");
    }
  }, [open, query]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const categories = facets?.categories ?? [];
  const scalars = facets?.scalars ?? [];

  // Categories are grouped by domain so the rail reads as a directory rather
  // than an alphabetised pile. The numeric dimensions are one extra entry.
  const rail = useMemo(() => {
    const groups = new Map<string, FacetCategory[]>();
    categories.forEach((c) => {
      const list = groups.get(c.group) ?? [];
      list.push(c);
      groups.set(c.group, list);
    });
    return [...groups.entries()];
  }, [categories]);

  const active = useMemo(
    () => categories.find((c) => c.id === category) ?? categories[0] ?? null,
    [categories, category],
  );

  const activeCount =
    draft.attrs.length +
    draft.scalars.length +
    draft.sourceTypes.length +
    (draft.status !== "all" ? 1 : 0);

  const options = useMemo(() => {
    if (!active) return [];
    const needle = search.trim().toLowerCase();
    if (!needle) return active.options;
    return active.options.filter((o) => o.toLowerCase().includes(needle));
  }, [active, search]);

  if (!open) return null;

  // The directory is a backend fetch like any other. While it is in flight the
  // dialog keeps its shape and fills both panes with skeletons, rather than
  // showing an empty frame that snaps into place when the data lands.
  if (!facets) {
    return (
      <div
        className="modal-backdrop"
        role="dialog"
        aria-modal="true"
        aria-busy="true"
        aria-label="Filter signals"
        onClick={(event) => {
          if (event.target === event.currentTarget) onClose();
        }}
      >
        <div className="modal modal--wide">
          <div className="modal__head">
            <h2 className="modal__title">Filter signals</h2>
            <span className="mono">Loading directory…</span>
          </div>
          <div className="modal__body">
            <nav className="modal__categories">
              {Array.from({ length: 10 }, (_, i) => (
                <div
                  key={i}
                  className="skeleton modal__category-skeleton"
                  style={{ width: `${55 + ((i * 13) % 35)}%` }}
                />
              ))}
            </nav>
            <div className="modal__options">
              {Array.from({ length: 12 }, (_, i) => (
                <div
                  key={i}
                  className="skeleton modal__option-skeleton"
                  style={{ width: `${45 + ((i * 17) % 45)}%` }}
                />
              ))}
            </div>
          </div>
          <div className="modal__foot">
            <span className="mono">&nbsp;</span>
            <Button variant="ghost" size="sm" onClick={onClose}>
              Cancel
            </Button>
          </div>
        </div>
      </div>
    );
  }

  const has = (kind: string, value: string) =>
    draft.attrs.some((a) => a.kind === kind && a.value === value);

  const toggle = (kind: string, value: string) =>
    setDraft((prev) => ({
      ...prev,
      attrs: has(kind, value)
        ? prev.attrs.filter((a) => !(a.kind === kind && a.value === value))
        : [...prev.attrs, { kind, value }],
    }));

  const scalarValue = (field: string): number | null =>
    draft.scalars.find((s) => s.field === field)?.min ?? null;

  const setScalar = (field: string, min: number | null) =>
    setDraft((prev) => ({
      ...prev,
      scalars:
        min === null
          ? prev.scalars.filter((s) => s.field !== field)
          : [...prev.scalars.filter((s) => s.field !== field), { field, min }],
    }));

  const labelFor = (kind: string) =>
    categories.find((c) => c.id === kind)?.label ?? kind;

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
      <div className="modal modal--wide">
        <div className="modal__head">
          <h2 className="modal__title">Filter signals</h2>
          <span className="mono">
            {activeCount} active {activeCount === 1 ? "filter" : "filters"} ·{" "}
            {categories.length + (scalars.length ? 1 : 0)} categories
          </span>
        </div>

        {/* Applied filters stay visible while more are added, so combining
            them is a visible act rather than something to remember. */}
        {(draft.attrs.length > 0 || draft.scalars.length > 0) && (
          <div className="modal__applied">
            {draft.attrs.map((a) => (
              <span key={`${a.kind}:${a.value}`} className="chip">
                <span className="chip__kind">{labelFor(a.kind)}</span>
                {a.value}
                <button
                  type="button"
                  className="chip__remove"
                  aria-label={`Remove ${a.kind} ${a.value}`}
                  onClick={() => toggle(a.kind, a.value)}
                >
                  ✕
                </button>
              </span>
            ))}
            {draft.scalars.map((s) => (
              <span key={s.field} className="chip">
                <span className="chip__kind">
                  {scalars.find((x) => x.id === s.field)?.label ?? s.field}
                </span>
                ≥ {s.min}
                <button
                  type="button"
                  className="chip__remove"
                  aria-label={`Remove minimum ${s.field}`}
                  onClick={() => setScalar(s.field, null)}
                >
                  ✕
                </button>
              </span>
            ))}
            <button
              type="button"
              className="chip__remove modal__clear"
              onClick={() => setDraft((p) => ({ ...p, attrs: [], scalars: [] }))}
            >
              clear filters
            </button>
          </div>
        )}

        <div className="modal__body">
          <nav className="modal__categories" aria-label="Filter categories">
            {rail.map(([group, items]) => (
              <div key={group} className="modal__category-group">
                <span className="modal__category-group-label">{group}</span>
                {items.map((item) => {
                  const applied = draft.attrs.filter(
                    (a) => a.kind === item.id,
                  ).length;
                  const current = (active?.id ?? "") === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`modal__category${
                        current ? " modal__category--active" : ""
                      }`}
                      onClick={() => {
                        setCategory(item.id);
                        setSearch("");
                        searchRef.current?.focus();
                      }}
                      aria-current={current}
                    >
                      <span style={{ flex: 1, textAlign: "left" }}>
                        {item.label}
                      </span>
                      {applied > 0 && (
                        <span className="modal__category-count">{applied} ✓</span>
                      )}
                    </button>
                  );
                })}
              </div>
            ))}

            {scalars.length > 0 && (
              <div className="modal__category-group">
                <span className="modal__category-group-label">Thresholds</span>
                <button
                  type="button"
                  className={`modal__category${
                    category === "__scalars"
                      ? " modal__category--active"
                      : ""
                  }`}
                  onClick={() => setCategory("__scalars")}
                  aria-current={category === "__scalars"}
                >
                  <span style={{ flex: 1, textAlign: "left" }}>
                    Score &amp; evidence
                  </span>
                  {draft.scalars.length > 0 && (
                    <span className="modal__category-count">
                      {draft.scalars.length} ✓
                    </span>
                  )}
                </button>
              </div>
            )}
          </nav>

          <div className="modal__options">
            {category === "__scalars" ? (
              <ScalarPanel
                scalars={scalars}
                valueFor={scalarValue}
                onChange={setScalar}
              />
            ) : active ? (
              <>
                <p className="modal__source-note mono">{active.source}</p>
                <input
                  ref={searchRef}
                  className="modal__filter-search"
                  type="search"
                  value={search}
                  placeholder={`Find a ${active.label.toLowerCase()}…`}
                  aria-label={`Search ${active.label} values`}
                  onChange={(e) => setSearch(e.target.value)}
                />
                {options.length === 0 && (
                  <p className="empty-state">No values match “{search}”</p>
                )}
                {options.map((option) => {
                  const on = has(active.id, option);
                  return (
                    <button
                      key={option}
                      type="button"
                      className="modal__option"
                      onClick={() => toggle(active.id, option)}
                      aria-pressed={on}
                    >
                      <span
                        className={`modal__option-mark${
                          on ? " modal__option-mark--on" : ""
                        }`}
                      >
                        {on ? "✓" : ""}
                      </span>
                      <span style={{ flex: 1 }}>{option}</span>
                    </button>
                  );
                })}
              </>
            ) : (
              <p className="empty-state">
                No filterable attributes in the corpus yet — run a scan first.
              </p>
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
            Reset everything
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

/**
 * The numeric dimensions.
 *
 * Each slider's bounds are the corpus's real min and max for that column, and
 * `measured` says how many signals actually carry the value - a floor on a
 * column most records never measured excludes them rather than treating the
 * gap as zero, which is what the note says out loud.
 */
function ScalarPanel({
  scalars,
  valueFor,
  onChange,
}: {
  scalars: FacetScalar[];
  valueFor: (field: string) => number | null;
  onChange: (field: string, min: number | null) => void;
}) {
  return (
    <>
      <p className="modal__source-note mono">
        Minimums, applied by the backend before paging. A signal with no value
        for a dimension is excluded when that dimension has a floor, never
        counted as zero.
      </p>
      {scalars.map((scalar) => {
        const value = valueFor(scalar.id);
        const step = scalar.max - scalar.min > 20 ? 1 : 0.1;
        return (
          <div key={scalar.id} className="modal__scalar">
            <div className="modal__scalar-head">
              <span>{scalar.label}</span>
              <span className="mono">
                {value === null ? "any" : `≥ ${value}`}
              </span>
            </div>
            <input
              className="time-range__input"
              style={{ width: "100%" }}
              type="range"
              min={scalar.min}
              max={scalar.max}
              step={step}
              value={value ?? scalar.min}
              aria-label={`Minimum ${scalar.label}`}
              onChange={(e) => {
                const next = Number(e.target.value);
                onChange(scalar.id, next <= scalar.min ? null : next);
              }}
            />
            <span className="mono modal__scalar-range">
              corpus {scalar.min.toLocaleString(undefined, {
                maximumFractionDigits: 2,
              })}
              {" – "}
              {scalar.max.toLocaleString(undefined, { maximumFractionDigits: 2 })}
              {" · "}
              {scalar.measured.toLocaleString()} measured
            </span>
          </div>
        );
      })}
    </>
  );
}

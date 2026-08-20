import "./controls.css";

interface PaginationProps {
  page: number;
  pageCount: number;
  total: number;
  pageSize: number;
  hasNext: boolean;
  hasPrevious: boolean;
  onNext: () => void;
  onPrevious: () => void;
  onGoTo: (page: number) => void;
  /** Pages currently resident in the client cache. */
  cached?: number;
}

/** A short window of page numbers around the current one. */
function pageWindow(page: number, pageCount: number): number[] {
  const span = 2;
  const start = Math.max(1, Math.min(page - span, pageCount - span * 2));
  const end = Math.min(pageCount, Math.max(page + span, span * 2 + 1));
  const pages: number[] = [];
  for (let i = start; i <= end; i += 1) pages.push(i);
  return pages;
}

export function Pagination({
  page,
  pageCount,
  total,
  pageSize,
  hasNext,
  hasPrevious,
  onNext,
  onPrevious,
  onGoTo,
  cached = 0,
}: PaginationProps) {
  if (total === 0) return null;

  const first = (page - 1) * pageSize + 1;
  const last = Math.min(page * pageSize, total);

  return (
    <nav className="pager" aria-label="Signal pages">
      <span className="pager__meta">
        {first.toLocaleString()}–{last.toLocaleString()} of {total.toLocaleString()}
      </span>

      <div className="pager__pages">
        <button
          type="button"
          className="pager__page"
          onClick={onPrevious}
          disabled={!hasPrevious}
          aria-label="Previous page"
        >
          ←
        </button>

        {pageWindow(page, pageCount).map((n) => (
          <button
            key={n}
            type="button"
            className={`pager__page${n === page ? " pager__page--current" : ""}`}
            onClick={() => onGoTo(n)}
            aria-current={n === page ? "page" : undefined}
          >
            {n}
          </button>
        ))}

        <button
          type="button"
          className="pager__page"
          onClick={onNext}
          disabled={!hasNext}
          aria-label="Next page"
        >
          →
        </button>
      </div>

      <span className="pager__meta">
        page {page} / {pageCount}
        {cached > 1 && ` · ${cached} cached`}
      </span>
    </nav>
  );
}

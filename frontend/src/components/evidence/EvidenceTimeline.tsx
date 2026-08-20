import type { TimelinePoint } from "@/types/evidence";
import "./evidence.css";

interface EvidenceTimelineProps {
  timeline: TimelinePoint[];
  /** Whatever the inspector is currently showing (pinned or hovered). */
  activeEvidenceId?: string | null;
  /** The row the user has committed to; survives the pointer leaving. */
  pinnedEvidenceId?: string | null;
  onHover?: (evidenceId: string | null) => void;
  onPin?: (evidenceId: string | null) => void;
  /** Rendered as the terminal marker when the signal actually surfaced. */
  surfaced?: boolean;
}

function formatDate(iso: string): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date
    .toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" })
    .toUpperCase();
}

/**
 * Evidence accumulation over time.
 *
 * Every row is a real document with a real publication date. There is no
 * looping animation: the sequence is the historical record.
 *
 * Two levels of interaction, because reading a record and skimming the list
 * are different jobs: hovering previews a row in the inspector, clicking pins
 * it there so the pointer can leave and the text can be selected and copied.
 */
export function EvidenceTimeline({
  timeline,
  activeEvidenceId = null,
  pinnedEvidenceId = null,
  onHover,
  onPin,
  surfaced = false,
}: EvidenceTimelineProps) {
  if (!timeline.length) {
    return <p className="empty-state">No dated evidence recorded</p>;
  }

  return (
    <div className="timeline">
      {timeline.map((point) => {
        const active = point.evidenceId === activeEvidenceId;
        const pinned = point.evidenceId === pinnedEvidenceId;
        return (
          <div
            key={point.evidenceId}
            className={`timeline__row${active ? " timeline__row--active" : ""}${
              pinned ? " timeline__row--pinned" : ""
            }`}
            onMouseEnter={() => onHover?.(point.evidenceId)}
            onMouseLeave={() => onHover?.(null)}
            // Clicking the same row again releases it, so the control is its
            // own undo rather than needing a separate affordance.
            onClick={() => onPin?.(pinned ? null : point.evidenceId)}
            role="button"
            tabIndex={0}
            aria-pressed={pinned}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onPin?.(pinned ? null : point.evidenceId);
              }
            }}
          >
            <span className="timeline__date">{formatDate(point.at)}</span>
            <span className="timeline__rail">
              <span className={`timeline__dot timeline__dot--${point.sourceType}`} />
            </span>
            <div className="timeline__content">
              <p className="timeline__title">
                {point.url ? (
                  <a href={point.url} target="_blank" rel="noreferrer noopener">
                    {point.title}
                  </a>
                ) : (
                  point.title
                )}
              </p>
              <div className="timeline__meta">
                <span className="mono">{point.sourceType}</span>
                <span className="mono">
                  {point.cumulativeEvidence} cumulative
                </span>
                {pinned && <span className="timeline__pin">Pinned</span>}
              </div>
            </div>
          </div>
        );
      })}

      {surfaced && (
        <div className="timeline__threshold">
          <span className="timeline__date">Now</span>
          <span className="timeline__rail">
            <span
              className="timeline__dot"
              style={{ borderColor: "var(--color-interactive)" }}
            />
          </span>
          <span className="timeline__threshold-mark">
            ↓ Signal threshold crossed
          </span>
        </div>
      )}
    </div>
  );
}

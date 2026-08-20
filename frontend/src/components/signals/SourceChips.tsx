import type { SourceType } from "@/types/signal";
import "./signals.css";

/** Source types are the evidence-diversity gate's currency, so they are always
 *  visible on a signal rather than hidden in a detail view. */
export function SourceChips({ sources }: { sources: SourceType[] }) {
  if (!sources.length) {
    return <span className="mono">no sources</span>;
  }
  return (
    <>
      {sources.map((source) => (
        <span key={source} className={`source-chip source-chip--${source}`}>
          {source}
        </span>
      ))}
    </>
  );
}

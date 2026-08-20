import { useEffect, useRef, useState } from "react";
import "./signals.css";

interface SignalScoreProps {
  score: number;
  previousScore?: number | null;
  size?: "lg" | "md" | "sm";
}

/**
 * The score, with its delta when one is known.
 *
 * The value is rendered exactly as the backend reported it. The only client
 * behaviour is a one-shot flash when it changes, which communicates "this just
 * moved" during a live demo.
 */
export function SignalScore({
  score,
  previousScore = null,
  size = "md",
}: SignalScoreProps) {
  const [changed, setChanged] = useState(false);
  const lastScore = useRef(score);

  useEffect(() => {
    if (lastScore.current !== score) {
      setChanged(true);
      lastScore.current = score;
      const timer = window.setTimeout(() => setChanged(false), 900);
      return () => window.clearTimeout(timer);
    }
    return undefined;
  }, [score]);

  const delta =
    previousScore !== null && previousScore !== undefined
      ? score - previousScore
      : null;

  return (
    <div className="signal-score">
      <span
        className={`signal-score__value signal-score__value--${size}${
          changed ? " signal-score__value--changed" : ""
        }`}
      >
        {score.toFixed(1)}
      </span>
      {delta !== null && Math.abs(delta) > 0.05 && (
        <span
          className={`signal-score__delta signal-score__delta--${
            delta > 0 ? "up" : "down"
          }`}
        >
          {delta > 0 ? "+" : ""}
          {delta.toFixed(1)}
        </span>
      )}
    </div>
  );
}

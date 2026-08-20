import type { Funnel } from "@/types/signal";
import "./selectivity.css";

interface SelectivityPipelineProps {
  funnel: Funnel | null;
  explanation?: Record<string, string>;
  loading?: boolean;
}

interface Stage {
  key: keyof Funnel;
  label: string;
  removedKey?: keyof Funnel;
}

const STAGES: Stage[] = [
  { key: "pairsEvaluated", label: "Candidate pairs evaluated" },
  {
    key: "afterKnownFilter",
    label: "After known-relationship filter",
    removedKey: "suppressedKnown",
  },
  {
    key: "afterDiversityGate",
    label: "After 2-source-type gate",
    removedKey: "suppressedDiversity",
  },
  {
    key: "afterEnrichment",
    label: "After enrichment + FDR",
    removedKey: "suppressedEnrichment",
  },
  { key: "surfaced", label: "Signals surfaced", removedKey: "suppressedScore" },
];

/**
 * The denominator, drawn as the pipeline it actually is.
 *
 * This answers the only question that separates a radar from a random
 * co-occurrence generator: how many things were tested before this one was
 * shown. Every number comes from the backend funnel.
 */
export function SelectivityPipeline({
  funnel,
  explanation = {},
  loading = false,
}: SelectivityPipelineProps) {
  if (loading) {
    return (
      <div className="selectivity">
        {STAGES.map((stage) => (
          <div key={stage.key} className="selectivity__row">
            <div className="skeleton" style={{ height: 28, width: 120 }} />
          </div>
        ))}
      </div>
    );
  }

  if (!funnel) {
    return (
      <p className="empty-state">
        No completed run yet — selectivity appears once the detector has run.
      </p>
    );
  }

  const top = Math.max(funnel.pairsEvaluated, 1);

  return (
    <div className="selectivity">
      {STAGES.map((stage, index) => {
        const value = funnel[stage.key];
        const removed = stage.removedKey ? funnel[stage.removedKey] : 0;
        const width = Math.max((value / top) * 100, 0.6);
        const isFinal = index === STAGES.length - 1;

        return (
          <div key={stage.key} className="selectivity__row">
            <div className="selectivity__figures">
              <span
                className={`selectivity__value${
                  isFinal ? " selectivity__value--final" : ""
                }`}
              >
                {value.toLocaleString()}
              </span>
              <div className="selectivity__labels">
                <span className="selectivity__label">{stage.label}</span>
                {explanation[
                  stage.key === "pairsEvaluated"
                    ? "pairs_evaluated"
                    : stage.key === "afterKnownFilter"
                      ? "after_known_filter"
                      : stage.key === "afterDiversityGate"
                        ? "after_diversity_gate"
                        : stage.key === "afterEnrichment"
                          ? "after_enrichment"
                          : "surfaced"
                ] && (
                  <span className="selectivity__explain">
                    {
                      explanation[
                        stage.key === "pairsEvaluated"
                          ? "pairs_evaluated"
                          : stage.key === "afterKnownFilter"
                            ? "after_known_filter"
                            : stage.key === "afterDiversityGate"
                              ? "after_diversity_gate"
                              : stage.key === "afterEnrichment"
                                ? "after_enrichment"
                                : "surfaced"
                      ]
                    }
                  </span>
                )}
              </div>
              {removed > 0 && (
                <span className="selectivity__removed">
                  −{removed.toLocaleString()} removed
                </span>
              )}
            </div>
            <div className="selectivity__bar-track">
              <div
                className={`selectivity__bar${
                  isFinal ? " selectivity__bar--final" : ""
                }`}
                style={{ width: `${width}%` }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}

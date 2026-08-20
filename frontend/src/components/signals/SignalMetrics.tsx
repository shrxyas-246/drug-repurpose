import { Meter } from "@/components/ui/Meter";
import type { Signal } from "@/types/signal";
import "./signals.css";

interface MetricProps {
  label: string;
  value: string;
  /** 0-100 for the bar; omit when the value is not on that scale. */
  scale?: number;
  note?: string;
}

function Metric({ label, value, scale, note }: MetricProps) {
  return (
    <div className="metric">
      <div className="metric__head">
        <span className="mono">{label}</span>
        <span className="metric__value">{value}</span>
      </div>
      {scale !== undefined && <Meter value={scale} label={label} />}
      {note && <p className="metric__note">{note}</p>}
    </div>
  );
}

function formatEnrichment(signal: Signal): string {
  if (signal.enrichment === null) return "not tested";
  return `${signal.enrichment.toFixed(1)}×`;
}

function formatQ(signal: Signal): string {
  if (signal.enrichmentQ === null) return "Not available";
  return `q = ${signal.enrichmentQ.toExponential(1)} (Benjamini-Hochberg)`;
}

/**
 * The six scoring components plus the statistics behind the gate.
 *
 * Every figure is backend-produced. The component notes come from the
 * `breakdown.notes` the scoring engine attaches, so the explanation the user
 * reads is the one the engine actually recorded.
 */
export function SignalMetrics({ signal }: { signal: Signal }) {
  const notes = signal.breakdown?.notes ?? [];
  const noteFor = (prefix: string) =>
    notes.find((n) => n.toLowerCase().startsWith(prefix))?.split(": ").slice(1).join(": ");

  return (
    <div className="signal-metrics">
      <Metric
        label="Signal score"
        value={signal.score.toFixed(1)}
        scale={signal.score}
        note="Weighted sum of the six components below, discounted by contradiction."
      />
      <Metric
        label="Novelty"
        value={signal.novelty.toFixed(0)}
        scale={signal.novelty}
        note={noteFor("novelty")}
      />
      <Metric
        label="Biological relevance"
        value={signal.biologicalRelevance.toFixed(0)}
        scale={signal.biologicalRelevance}
        note={noteFor("biological")}
      />
      <Metric
        label="Evidence diversity"
        value={signal.evidenceDiversity.toFixed(0)}
        scale={signal.evidenceDiversity}
        note={noteFor("evidence diversity")}
      />
      <Metric
        label="Recency / velocity"
        value={signal.recencyVelocity.toFixed(0)}
        scale={signal.recencyVelocity}
        note={noteFor("recency")}
      />
      <Metric
        label="Clinical momentum"
        value={signal.clinicalMomentum.toFixed(0)}
        scale={signal.clinicalMomentum}
        note={noteFor("clinical momentum")}
      />
      <Metric
        label="Enrichment"
        value={formatEnrichment(signal)}
        note={formatQ(signal)}
      />
      <Metric
        label="Evidence growth"
        value={`${signal.evidenceGrowth.toFixed(2)}×`}
        note="Recent-window evidence against the window before it."
      />
      {signal.contradictionPenalty > 0 && (
        <Metric
          label="Contradiction penalty"
          value={signal.contradictionPenalty.toFixed(0)}
          scale={signal.contradictionPenalty}
          note={noteFor("contradiction")}
        />
      )}
    </div>
  );
}

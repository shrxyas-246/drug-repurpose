import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { submitFeedback } from "@/services/signals";
import type { FeedbackAction } from "@/types/signal";

interface FeedbackControlsProps {
  signalId: string;
  initialAction?: FeedbackAction | null;
}

const ACTIONS: Array<{ action: FeedbackAction; label: string }> = [
  { action: "confirm", label: "Confirm" },
  { action: "reject", label: "Reject" },
  { action: "uncertain", label: "Uncertain" },
];

/**
 * Expert triage. Persisted through the backend; the acknowledgement is a quiet
 * mono line rather than an animation, because the point is the record, not the
 * gesture.
 */
export function FeedbackControls({
  signalId,
  initialAction = null,
}: FeedbackControlsProps) {
  const [selected, setSelected] = useState<FeedbackAction | null>(initialAction);
  const [pending, setPending] = useState<FeedbackAction | null>(null);
  const [acknowledgement, setAcknowledgement] = useState<string>("");
  const [error, setError] = useState<string>("");

  async function handle(action: FeedbackAction) {
    setPending(action);
    setError("");
    try {
      const summary = await submitFeedback(signalId, action);
      setSelected(action);
      const total = Object.values(summary).reduce((a, b) => a + b, 0);
      const stamp = new Date().toLocaleTimeString("en-GB");
      setAcknowledgement(`Feedback logged · ${stamp} · ${total} total on record`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not record feedback");
    } finally {
      setPending(null);
    }
  }

  return (
    <div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-3)" }}>
        {ACTIONS.map(({ action, label }) => (
          <Button
            key={action}
            variant="secondary"
            active={selected === action}
            disabled={pending !== null}
            onClick={() => handle(action)}
            aria-pressed={selected === action}
          >
            {pending === action ? "Recording…" : label}
          </Button>
        ))}
      </div>
      {acknowledgement && (
        <p className="mono" style={{ marginTop: "var(--space-3)" }}>
          {acknowledgement}
        </p>
      )}
      {error && (
        <p className="mono" style={{ marginTop: "var(--space-3)", color: "var(--color-danger)" }}>
          {error}
        </p>
      )}
    </div>
  );
}

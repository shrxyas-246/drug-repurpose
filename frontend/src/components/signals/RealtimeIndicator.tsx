import "./controls.css";

interface RealtimeIndicatorProps {
  /** Reprocessing triggered by an incoming event. */
  active: boolean;
  detail?: string;
}

/**
 * Sits directly above the signal cards while a realtime event is being
 * reprocessed. Deliberately small: the dashboard stays readable, because
 * hiding the context the user is comparing against would defeat the purpose.
 */
export function RealtimeIndicator({ active, detail }: RealtimeIndicatorProps) {
  if (!active) return null;
  return (
    <div className="realtime-bar" role="status" aria-live="polite">
      <span className="realtime-bar__spinner" aria-hidden="true" />
      <span>Updating signals…</span>
      {detail && <span style={{ opacity: 0.75 }}>{detail}</span>}
    </div>
  );
}

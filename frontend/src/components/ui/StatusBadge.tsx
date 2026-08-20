import "./ui.css";

export type BadgeStatus = "online" | "degraded" | "offline" | "unknown";

interface StatusBadgeProps {
  status: BadgeStatus;
  label: string;
  /** Optional trailing detail, e.g. a freshness string. */
  detail?: string;
}

/**
 * Status is never inferred optimistically: "unknown" is a real state and is
 * shown as such rather than being rounded up to "online".
 */
export function StatusBadge({ status, label, detail }: StatusBadgeProps) {
  return (
    <span className={`status-badge status-badge--${status}`}>
      <span className="status-badge__dot" aria-hidden="true" />
      <span>{label}</span>
      {detail && <span style={{ color: "var(--color-text-muted)" }}>· {detail}</span>}
      <span className="visually-hidden">status: {status}</span>
    </span>
  );
}

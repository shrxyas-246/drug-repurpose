import "./ui.css";

interface MeterProps {
  /** 0-100. Values outside the range are clamped rather than overflowing. */
  value: number;
  muted?: boolean;
  label?: string;
}

export function Meter({ value, muted = false, label }: MeterProps) {
  const clamped = Math.max(0, Math.min(100, value));
  return (
    <span
      className={`meter${muted ? " meter--muted" : ""}`}
      role="meter"
      aria-valuenow={Math.round(clamped)}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={label}
    >
      <span className="meter__fill" style={{ width: `${clamped}%` }} />
    </span>
  );
}

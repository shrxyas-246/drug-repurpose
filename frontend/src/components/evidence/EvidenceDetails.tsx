import type { Evidence } from "@/types/evidence";
import "./evidence.css";

interface FieldProps {
  label: string;
  value?: string | null;
}

/** Missing metadata is stated as missing. Nothing is invented to fill a gap. */
function Field({ label, value }: FieldProps) {
  const present = value !== undefined && value !== null && value !== "";
  return (
    <div className="evidence-inspector__field">
      <span className="mono">{label}</span>
      <p
        className={`evidence-inspector__value${
          present ? "" : " evidence-inspector__value--muted"
        }`}
      >
        {present ? value : "Not available"}
      </p>
    </div>
  );
}

interface EvidenceDetailsProps {
  evidence: Evidence | null;
  /** True when the record is pinned rather than merely previewed. */
  pinned?: boolean;
  onClear?: () => void;
}

export function EvidenceDetails({
  evidence,
  pinned = false,
  onClear,
}: EvidenceDetailsProps) {
  if (!evidence) {
    return (
      <div className="evidence-inspector">
        <span className="mono">Evidence inspector</span>
        <p className="evidence-inspector__value evidence-inspector__value--muted">
          Hover a timeline row to preview it, or click one to pin it here.
        </p>
      </div>
    );
  }

  const contribution = [
    evidence.entities.drugs.length ? `drugs: ${evidence.entities.drugs.join(", ")}` : "",
    evidence.entities.diseases.length
      ? `diseases: ${evidence.entities.diseases.join(", ")}`
      : "",
    evidence.entities.genes.length ? `genes: ${evidence.entities.genes.join(", ")}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="evidence-inspector">
      <div className="evidence-inspector__head">
        <span className="mono">
          {pinned ? "Pinned record" : "Preview"}
        </span>
        {pinned && onClear && (
          <button
            type="button"
            className="button button--ghost button--sm"
            onClick={onClear}
          >
            Clear
          </button>
        )}
      </div>
      <Field label="Source type" value={evidence.sourceType} />
      <Field label="External identifier" value={evidence.sourceId} />
      <Field label="Title" value={evidence.title} />
      <Field
        label="Publication date"
        value={evidence.publishedAt ? evidence.publishedAt.slice(0, 10) : ""}
      />
      <Field label="Venue" value={evidence.venue} />
      <Field
        label="Authors"
        value={
          evidence.authors.length
            ? evidence.authors.slice(0, 6).join(", ") +
              (evidence.authors.length > 6 ? ` +${evidence.authors.length - 6}` : "")
            : ""
        }
      />
      <Field
        label="Institution"
        value={evidence.institutions.length ? evidence.institutions[0] : ""}
      />
      <Field label="Stance" value={evidence.stance} />
      <Field label="Entities contributed" value={contribution} />
    </div>
  );
}

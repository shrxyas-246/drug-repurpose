import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { PageContainer } from "@/components/layout/PageContainer";
import { SectionLabel } from "@/components/ui/SectionLabel";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { Divider } from "@/components/ui/Divider";
import { SignalScore } from "@/components/signals/SignalScore";
import { SignalMetrics } from "@/components/signals/SignalMetrics";
import { SourceChips } from "@/components/signals/SourceChips";
import { EvidenceTimeline } from "@/components/evidence/EvidenceTimeline";
import { EvidenceDetails } from "@/components/evidence/EvidenceDetails";
import { EvidenceNode } from "@/components/evidence/EvidenceNode";
import { EvidenceGraphPlaceholder } from "@/components/evidence/EvidenceGraphPlaceholder";
import { FeedbackControls } from "@/components/feedback/FeedbackControls";
import { useSignal } from "@/hooks/useSignal";
import { useWebSocket } from "@/hooks/useWebSocket";
import "./pages.css";

export function SignalDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { signal, evidence, timeline, graph, feedback, loading, error, reload } =
    useSignal(id);
  const { events } = useWebSocket();
  // Two-level selection: a hover previews, a click pins. `shown` is what the
  // inspector displays, and a pin always wins so the pointer can leave.
  const [hoveredEvidenceId, setHoveredEvidenceId] = useState<string | null>(null);
  const [pinnedEvidenceId, setPinnedEvidenceId] = useState<string | null>(null);
  const activeEvidenceId = pinnedEvidenceId ?? hoveredEvidenceId;
  const [previousScore, setPreviousScore] = useState<number | null>(null);

  // When the backend reports this signal moving, remember the old value so the
  // delta shown is a real before/after, then reload from the backend.
  const relevantEvent = events.find((entry) => {
    const raw = entry.event as Record<string, unknown>;
    return (
      (entry.event.type === "SIGNAL_SURFACED" ||
        entry.event.type === "SIGNAL_UPDATED") &&
      raw.signal_id === id
    );
  });

  useEffect(() => {
    if (!relevantEvent || !signal) return;
    const raw = relevantEvent.event as Record<string, unknown>;
    const incoming = typeof raw.score === "number" ? raw.score : null;
    if (incoming !== null && Math.abs(incoming - signal.score) > 0.05) {
      setPreviousScore(signal.score);
      void reload();
    }
  }, [relevantEvent, signal, reload]);

  const activeEvidence = useMemo(
    () => evidence.find((item) => item.id === activeEvidenceId) ?? null,
    [evidence, activeEvidenceId],
  );

  // Escape releases a pin, which is the shortcut people reach for first.
  useEffect(() => {
    if (!pinnedEvidenceId) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setPinnedEvidenceId(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pinnedEvidenceId]);

  if (loading) {
    return (
      <PageContainer>
        <div className="detail-head">
          <div className="skeleton" style={{ height: 18, width: 160, marginBottom: 24 }} />
          <div className="skeleton" style={{ height: 56, width: "62%" }} />
        </div>
      </PageContainer>
    );
  }

  if (error || !signal) {
    return (
      <PageContainer>
        <div className="page-section">
          <div className="notice notice--error">
            <strong>Signal unavailable.</strong> {error ?? "Not found."}
          </div>
          <p style={{ marginTop: "var(--space-5)" }}>
            <Link to="/" className="button button--secondary">
              ← Back to radar
            </Link>
          </p>
        </div>
      </PageContainer>
    );
  }

  const suppressed = signal.status !== "surfaced";

  return (
    <>
      <PageContainer>
        {/* --------------------------------------------------------- head */}
        <header className="detail-head">
          <div className="detail-head__top">
            <Link to="/" className="mono">
              ← Signals
            </Link>
            <StatusBadge
              status={suppressed ? "degraded" : "online"}
              label={suppressed ? signal.status.replace(/_/g, " ") : "Surfaced / active"}
            />
          </div>

          <SectionLabel>Emerging repurposing signal</SectionLabel>

          <h1 className="detail-head__title display" style={{ marginTop: "var(--space-4)" }}>
            {signal.drugName}
            <em>→</em>
            {signal.diseaseName}
          </h1>

          <div className="detail-head__facts">
            <div>
              <SignalScore
                score={signal.score}
                previousScore={previousScore}
                size="lg"
              />
              <span className="mono detail-head__fact-label">Signal score</span>
            </div>
            <div>
              <div style={{ display: "flex", gap: "var(--space-2)", flexWrap: "wrap" }}>
                <SourceChips sources={signal.sourceTypes} />
              </div>
              <span className="mono detail-head__fact-label">
                {signal.sourceTypes.length} distinct source types
              </span>
            </div>
            <div>
              <span className="numeric" style={{ fontSize: "var(--text-lg)" }}>
                {signal.evidenceIds.length}
              </span>
              <span className="mono detail-head__fact-label">Documents</span>
            </div>
            <div>
              <span className="numeric" style={{ fontSize: "var(--text-lg)" }}>
                {signal.firstSeenAt ? signal.firstSeenAt.slice(0, 10) : "—"}
              </span>
              <span className="mono detail-head__fact-label">First detected</span>
            </div>
            <div>
              <span className="numeric" style={{ fontSize: "var(--text-lg)" }}>
                {signal.lastUpdatedAt ? signal.lastUpdatedAt.slice(0, 10) : "—"}
              </span>
              <span className="mono detail-head__fact-label">Last updated</span>
            </div>
          </div>

          {suppressed && signal.suppressionReason && (
            <div className="notice" style={{ marginTop: "var(--space-6)" }}>
              <strong>This candidate was suppressed.</strong>{" "}
              {signal.suppressionReason}
            </div>
          )}
        </header>

        <Divider strong />

        {/* ------------------------------------------------------ metrics */}
        <section className="page-section--tight page-section">
          <SectionLabel index="01">Why this scored what it scored</SectionLabel>
          <div style={{ marginTop: "var(--space-6)" }}>
            <SignalMetrics signal={signal} />
          </div>
        </section>

        <Divider />

        {/* -------------------------------------------------------- graph */}
        <section className="page-section--tight page-section">
          <SectionLabel index="02">Evidence network</SectionLabel>
          <div style={{ marginTop: "var(--space-5)" }}>
            <EvidenceGraphPlaceholder
              graph={graph}
              activeEvidenceId={activeEvidenceId}
              onSelectEvidence={setPinnedEvidenceId}
            />
          </div>
        </section>

        <Divider />

        {/* ------------------------------------------- timeline + inspector */}
        <section className="page-section--tight page-section">
          <div className="split">
            <div>
              <SectionLabel index="03">Why did this become a signal now?</SectionLabel>
              <div style={{ marginTop: "var(--space-5)" }}>
                <EvidenceTimeline
                  timeline={timeline}
                  activeEvidenceId={activeEvidenceId}
                  pinnedEvidenceId={pinnedEvidenceId}
                  onHover={setHoveredEvidenceId}
                  onPin={setPinnedEvidenceId}
                  surfaced={!suppressed}
                />
              </div>
            </div>
            <div>
              <SectionLabel index="04">Evidence inspector</SectionLabel>
              <div style={{ marginTop: "var(--space-5)" }}>
                <EvidenceDetails
                  evidence={activeEvidence}
                  pinned={pinnedEvidenceId !== null}
                  onClear={() => setPinnedEvidenceId(null)}
                />
              </div>
            </div>
          </div>
        </section>

        <Divider />

        {/* ----------------------------------------------------- evidence */}
        <section className="page-section--tight page-section">
          <SectionLabel index="05">
            {`Supporting evidence · ${evidence.length} document(s)`}
          </SectionLabel>
          <div style={{ marginTop: "var(--space-5)" }}>
            {evidence.length === 0 && (
              <p className="empty-state">No evidence records returned</p>
            )}
            {evidence.map((item) => (
              <EvidenceNode
                key={item.id}
                evidence={item}
                active={item.id === activeEvidenceId}
                onSelect={setHoveredEvidenceId}
              />
            ))}
          </div>
        </section>

        <Divider />

        {/* ----------------------------------------------------- feedback */}
        <section className="page-section--tight page-section">
          <SectionLabel index="06">Expert triage</SectionLabel>
          <p
            className="measure"
            style={{ margin: "var(--space-4) 0 var(--space-5)", color: "var(--color-text-secondary)" }}
          >
            Is this worth a researcher's time? Your answer is recorded against
            the signal.
          </p>
          <FeedbackControls
            signalId={signal.id}
            initialAction={feedback[0]?.action ?? null}
          />
        </section>
      </PageContainer>
    </>
  );
}

import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { PageContainer } from "@/components/layout/PageContainer";
import { SectionLabel } from "@/components/ui/SectionLabel";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { Button } from "@/components/ui/Button";
import { SignalFeed } from "@/components/signals/SignalFeed";
import { SelectivityPipeline } from "@/components/signals/SelectivityPipeline";
import { EventStream } from "@/components/signals/EventStream";
import { EvidenceGraphPlaceholder } from "@/components/evidence/EvidenceGraphPlaceholder";
import { useSignals } from "@/hooks/useSignals";
import { useWebSocket } from "@/hooks/useWebSocket";
import { fetchFunnelDetail, fetchSourceStatus } from "@/services/signals";
import type { SourceStatus } from "@/types/signal";
import type { EvidenceGraph } from "@/types/evidence";
import "./pages.css";

const STATUS_FILTERS = [
  { value: "surfaced", label: "Surfaced" },
  { value: "suppressed_known", label: "Known" },
  { value: "suppressed_diversity", label: "Low diversity" },
  { value: "suppressed_enrichment", label: "Not enriched" },
  { value: "all", label: "All" },
];

/** A small decorative-but-meaningful network for the hero: it is the shape of
 *  a signal (drug → target → disease with evidence), not random particles. */
const HERO_GRAPH: EvidenceGraph = {
  nodes: [
    { id: "d", label: "Drug", kind: "drug", x: 14, y: 50 },
    { id: "g1", label: "Target", kind: "gene", x: 44, y: 32 },
    { id: "g2", label: "Pathway", kind: "pathway", x: 46, y: 70 },
    { id: "s", label: "Disease", kind: "disease", x: 84, y: 48 },
    { id: "e1", label: "preprint", kind: "preprint", x: 30, y: 14 },
    { id: "e2", label: "trial", kind: "trial", x: 66, y: 84 },
    { id: "e3", label: "literature", kind: "literature", x: 68, y: 16 },
  ],
  edges: [
    { from: "d", to: "g1", kind: "relates" },
    { from: "d", to: "g2", kind: "relates" },
    { from: "g1", to: "s", kind: "relates" },
    { from: "g2", to: "s", kind: "relates" },
    { from: "e1", to: "d", kind: "mentions" },
    { from: "e2", to: "s", kind: "mentions" },
    { from: "e3", to: "g1", kind: "mentions" },
  ],
};

export function HomePage() {
  const [status, setStatus] = useState("surfaced");
  const { signals, funnel, run, loading, error, reload } = useSignals(status);
  const { events, state } = useWebSocket();
  const [sources, setSources] = useState<SourceStatus[]>([]);
  const [explanation, setExplanation] = useState<Record<string, string>>({});

  useEffect(() => {
    void fetchSourceStatus().then(setSources);
    void fetchFunnelDetail().then((detail) => {
      if (detail) setExplanation(detail.explanation);
    });
  }, []);

  // A surfaced-signal event means the backend produced something new; refresh
  // the feed rather than mutating client state, so the list stays backend-truth.
  const surfacedCount = events.filter(
    (e) => e.event.type === "SIGNAL_SURFACED",
  ).length;
  useEffect(() => {
    if (surfacedCount > 0) void reload();
  }, [surfacedCount, reload]);

  const eventsProcessed = useMemo(
    () => run?.funnel.evidenceIngested ?? 0,
    [run],
  );

  return (
    <>
      {/* ------------------------------------------------------------ hero */}
      <section className="hero">
        <PageContainer>
          <div className="hero__grid">
            <div>
              <div className="hero__eyebrow">
                <StatusBadge
                  status={state === "open" ? "online" : state === "demo" ? "degraded" : "offline"}
                  label="Live biomedical intelligence"
                />
              </div>

              <h1 className="hero__title display">
                See what <em>changed.</em>
                <br />
                Before everyone else does.
              </h1>

              <p className="hero__lede">
                We continuously monitor biomedical evidence — literature,
                preprints, patents and trial registrations — and surface
                drug–disease repurposing hypotheses at the moment the evidence
                starts to move.
              </p>

              <div className="hero__actions">
                <a href="#signals" className="button button--primary">
                  Explore signals →
                </a>
                <a href="#how" className="button button--ghost">
                  How it works
                </a>
              </div>
            </div>

            <div className="hero__visual">
              <EvidenceGraphPlaceholder graph={HERO_GRAPH} />
            </div>
          </div>
        </PageContainer>
      </section>

      {/* ------------------------------------------------------ data strip */}
      <PageContainer>
        <div className="data-strip">
          <div className="data-strip__cell">
            <div className="data-strip__value">
              {eventsProcessed.toLocaleString()}
            </div>
            <span className="mono">Evidence records processed</span>
          </div>
          <div className="data-strip__cell">
            <div className="data-strip__value">
              {(funnel?.pairsEvaluated ?? 0).toLocaleString()}
            </div>
            <span className="mono">Candidate pairs evaluated</span>
          </div>
          <div className="data-strip__cell">
            <div className="data-strip__value">
              {(
                (funnel?.suppressedKnown ?? 0) +
                (funnel?.suppressedDiversity ?? 0) +
                (funnel?.suppressedEnrichment ?? 0) +
                (funnel?.suppressedScore ?? 0)
              ).toLocaleString()}
            </div>
            <span className="mono">Candidates suppressed</span>
          </div>
          <div className="data-strip__cell">
            <div className="data-strip__value data-strip__value--accent">
              {(funnel?.surfaced ?? 0).toLocaleString()}
            </div>
            <span className="mono">Signals surfaced</span>
          </div>
        </div>
      </PageContainer>

      {/* --------------------------------------------------------- signals */}
      <section className="page-section" id="signals">
        <PageContainer>
          <div className="section-head">
            <div>
              <SectionLabel index="01">Recently surfaced</SectionLabel>
              <h2 className="section-head__title">
                What the radar is holding right now
              </h2>
            </div>
            <div className="section-head__filters">
              {STATUS_FILTERS.map((filter) => (
                <Button
                  key={filter.value}
                  size="sm"
                  variant="ghost"
                  active={status === filter.value}
                  onClick={() => setStatus(filter.value)}
                >
                  {filter.label}
                </Button>
              ))}
            </div>
          </div>

          <SignalFeed signals={signals} loading={loading} error={error} />
        </PageContainer>
      </section>

      {/* ------------------------------------------- live stream + sources */}
      <section className="page-section--tight page-section">
        <PageContainer>
          <div className="split">
            <div>
              <SectionLabel index="02">Live event stream</SectionLabel>
              <h2 className="section-head__title" style={{ marginBottom: "var(--space-5)" }}>
                Evidence, as it arrives
              </h2>
              <EventStream events={events} state={state} />
            </div>

            <div>
              <SectionLabel index="03">Monitored sources</SectionLabel>
              <div
                className="source-grid"
                style={{ marginTop: "var(--space-5)", gridTemplateColumns: "1fr" }}
              >
                {sources.map((source) => (
                  <div key={source.source} className="source-card">
                    <StatusBadge status={source.status} label={source.label} />
                    <p className="source-card__detail">
                      {source.detail}
                      {source.lastCheckedAt && (
                        <>
                          <br />
                          Last checked{" "}
                          {new Date(source.lastCheckedAt).toLocaleTimeString("en-GB", {
                            hour12: false,
                          })}
                        </>
                      )}
                    </p>
                  </div>
                ))}
                {sources.length === 0 && (
                  <p className="empty-state">Checking sources…</p>
                )}
              </div>
            </div>
          </div>
        </PageContainer>
      </section>

      {/* ----------------------------------------------------- selectivity */}
      <section className="page-section">
        <PageContainer>
          <div className="split">
            <div>
              <SectionLabel index="04">Selectivity</SectionLabel>
              <h2 className="section-head__title" style={{ marginBottom: "var(--space-6)" }}>
                Most candidates do not survive
              </h2>
              <SelectivityPipeline
                funnel={funnel}
                explanation={explanation}
                loading={loading}
              />
            </div>
            <div>
              <p className="measure" style={{ color: "var(--color-text-secondary)" }}>
                A surfaced signal is what remains after every candidate pair has
                been tested against known indications, background co-occurrence,
                and a hard two-source-type evidence gate.
              </p>
              <p
                className="measure"
                style={{ color: "var(--color-text-muted)", marginTop: "var(--space-4)" }}
              >
                The denominator travels with the results by design: a system that
                shows only its successes cannot be evaluated.
              </p>
            </div>
          </div>
        </PageContainer>
      </section>

      {/* ------------------------------------------------------------- how */}
      <section className="page-section" id="how">
        <PageContainer>
          <div className="editorial">
            <div>
              <SectionLabel index="05">How it detects</SectionLabel>
              <p className="editorial__statement">
                We do not simply collect scientific evidence.
                <br />
                We watch it <em>move.</em>
              </p>
            </div>

            <div className="steps">
              {[
                ["01", "Ingest incoming evidence", "Europe PMC, ClinicalTrials.gov, bioRxiv, patents"],
                ["02", "Normalize scientific entities", "RxNorm drugs, MONDO diseases, HGNC genes"],
                ["03", "Generate candidate relationships", "Drug × disease co-mention, promiscuity-capped"],
                ["04", "Suppress what is already known", "45,129-relationship indication reference"],
                ["05", "Test against chance", "Hypergeometric enrichment with FDR correction"],
                ["06", "Require converging evidence", "Hard gate: two or more distinct source types"],
                ["07", "Score and surface", "Six inspectable components, deterministic"],
              ].map(([index, label, note]) => (
                <div key={index} className="steps__item">
                  <span className="steps__index">{index}</span>
                  <div>
                    <p className="steps__label">{label}</p>
                    <p className="steps__note">{note}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div style={{ marginTop: "var(--space-7)" }}>
            <Link to="/demo" className="button button--primary">
              Run a live evidence injection →
            </Link>
          </div>
        </PageContainer>
      </section>
    </>
  );
}

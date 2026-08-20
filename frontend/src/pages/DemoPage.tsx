import { useEffect, useMemo, useState } from "react";
import { PageContainer } from "@/components/layout/PageContainer";
import { SectionLabel } from "@/components/ui/SectionLabel";
import { Button } from "@/components/ui/Button";
import { Divider } from "@/components/ui/Divider";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { EventStream } from "@/components/signals/EventStream";
import { SignalFeed } from "@/components/signals/SignalFeed";
import { SelectivityPipeline } from "@/components/signals/SelectivityPipeline";
import { useWebSocket } from "@/hooks/useWebSocket";
import { useSignals } from "@/hooks/useSignals";
import { injectEvidence } from "@/services/signals";
import { DEMO_MODE } from "@/services/api";
import type { LiveEventType } from "@/types/events";
import "./pages.css";

/** The lifecycle the backend walks an injected record through. */
const LIFECYCLE: Array<{ type: LiveEventType; label: string }> = [
  { type: "EVIDENCE_INGESTED", label: "Evidence discovered" },
  { type: "ENTITY_NORMALIZED", label: "Entities normalised" },
  { type: "CANDIDATE_CREATED", label: "Candidates generated" },
  { type: "SIGNAL_SURFACED", label: "Signal surfaced / suppressed" },
];

const PRESETS = [
  {
    id: "preprint",
    label: "Preprint",
    title: "Sildenafil attenuates pulmonary vascular remodelling in an experimental model",
    abstract:
      "We report that sildenafil reduced right ventricular pressure and PDE5A-dependent remodelling in experimental pulmonary arterial hypertension.",
  },
  {
    id: "trial",
    label: "Trial update",
    title: "An interventional study of sildenafil in pulmonary arterial hypertension",
    abstract:
      "This study evaluates sildenafil in adults with pulmonary arterial hypertension, measuring six-minute walk distance and pulmonary vascular resistance.",
  },
  {
    id: "mechanism",
    label: "Mechanistic report",
    title: "PDE5A inhibition and NOS3 signalling in pulmonary vascular tone",
    abstract:
      "Mechanistic evidence linking PDE5A inhibition to cGMP-mediated vasodilation implicates sildenafil in pulmonary arterial hypertension.",
  },
];

export function DemoPage() {
  const { events, state } = useWebSocket();
  const { signals, funnel, loading, error, reload } = useSignals("surfaced");
  const [title, setTitle] = useState(PRESETS[0].title);
  const [abstract, setAbstract] = useState(PRESETS[0].abstract);
  const [injecting, setInjecting] = useState(false);
  const [result, setResult] = useState<string>("");
  const [startedAt, setStartedAt] = useState<number | null>(null);

  /** Which lifecycle stages have been observed since the injection started. */
  const reached = useMemo(() => {
    if (startedAt === null) return new Set<LiveEventType>();
    const seen = new Set<LiveEventType>();
    events
      .filter((entry) => entry.receivedAt.getTime() >= startedAt)
      .forEach((entry) => {
        if (entry.event.type === "SIGNAL_SUPPRESSED") seen.add("SIGNAL_SURFACED");
        seen.add(entry.event.type);
      });
    return seen;
  }, [events, startedAt]);

  // Refresh the feed once the run finishes so the list reflects persisted state.
  const runCompleted = events.filter(
    (e) => startedAt !== null && e.event.type === "RUN_COMPLETED" &&
      e.receivedAt.getTime() >= startedAt,
  ).length;
  useEffect(() => {
    if (runCompleted > 0) void reload();
  }, [runCompleted, reload]);

  async function handleInject() {
    setInjecting(true);
    setResult("");
    setStartedAt(Date.now());
    const response = await injectEvidence({ title, abstract, sourceType: "demo" });
    setResult(
      response.ok
        ? `Accepted · ${response.detail}`
        : `Injection failed · ${response.detail}`,
    );
    setInjecting(false);
    void reload();
  }

  return (
    <PageContainer>
      <section className="page-section">
        <SectionLabel index="00">Live demonstration</SectionLabel>
        <h1
          className="display"
          style={{ fontSize: "clamp(2rem, 5vw, 3.4rem)", margin: "var(--space-4) 0" }}
        >
          Introduce one evidence event.
          <br />
          Watch the <em>real</em> pipeline respond.
        </h1>
        <p className="measure" style={{ color: "var(--color-text-secondary)" }}>
          The injected record is flagged as demo evidence and runs through
          normalisation, candidate generation, the known-relationship filter, the
          evidence-diversity gate and the scorer — the same code path as a record
          pulled from Europe PMC. It cannot satisfy the two-source gate on its
          own, so it can move a pair that real evidence already supports, but it
          cannot manufacture a signal.
        </p>

        {DEMO_MODE && (
          <div className="notice notice--info" style={{ marginTop: "var(--space-5)" }}>
            Running on local fixtures — the backend is not being contacted.
          </div>
        )}
      </section>

      <Divider strong />

      <section className="page-section--tight page-section">
        <div className="split">
          {/* ------------------------------------------------- control */}
          <div>
            <SectionLabel index="01">Demo control</SectionLabel>

            <div className="demo-panel" style={{ marginTop: "var(--space-5)" }}>
              <div className="demo-panel__field">
                <span className="mono">Preset</span>
                <div
                  style={{
                    display: "flex",
                    gap: "var(--space-2)",
                    flexWrap: "wrap",
                    marginTop: "var(--space-3)",
                  }}
                >
                  {PRESETS.map((preset) => (
                    <Button
                      key={preset.id}
                      size="sm"
                      variant="ghost"
                      active={title === preset.title}
                      onClick={() => {
                        setTitle(preset.title);
                        setAbstract(preset.abstract);
                      }}
                    >
                      {preset.label}
                    </Button>
                  ))}
                </div>
              </div>

              <label className="demo-panel__field" style={{ display: "block" }}>
                <span className="mono">Evidence title</span>
                <input
                  className="demo-panel__input"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                />
              </label>

              <label className="demo-panel__field" style={{ display: "block" }}>
                <span className="mono">Abstract</span>
                <textarea
                  className="demo-panel__textarea"
                  rows={5}
                  value={abstract}
                  onChange={(e) => setAbstract(e.target.value)}
                />
              </label>

              <Button
                variant="primary"
                onClick={handleInject}
                disabled={injecting || !title.trim()}
              >
                {injecting ? "Processing…" : "Inject evidence event →"}
              </Button>

              {result && (
                <p className="mono" style={{ marginTop: "var(--space-4)" }}>
                  {result}
                </p>
              )}

              <p
                className="mono"
                style={{ marginTop: "var(--space-4)", lineHeight: 1.6 }}
              >
                Note: a full injection re-scores the live corpus and may take
                some seconds.
              </p>
            </div>
          </div>

          {/* ----------------------------------------------- lifecycle */}
          <div>
            <SectionLabel index="02">Event lifecycle</SectionLabel>
            <div className="lifecycle" style={{ marginTop: "var(--space-5)" }}>
              {LIFECYCLE.map((stage) => {
                const done = reached.has(stage.type);
                const active = injecting && !done;
                return (
                  <div
                    key={stage.type}
                    className={`lifecycle__step${done ? " lifecycle__step--done" : ""}${
                      active ? " lifecycle__step--active" : ""
                    }`}
                  >
                    <span className="lifecycle__marker" />
                    <span>{stage.label}</span>
                    <span>{done ? "✓" : active ? "…" : ""}</span>
                  </div>
                );
              })}
            </div>

            <div style={{ marginTop: "var(--space-6)" }}>
              <StatusBadge
                status={state === "open" ? "online" : state === "demo" ? "degraded" : "offline"}
                label={
                  state === "open"
                    ? "WebSocket connected"
                    : state === "demo"
                      ? "Demo fixtures"
                      : "WebSocket offline"
                }
              />
            </div>
          </div>
        </div>
      </section>

      <Divider />

      <section className="page-section--tight page-section">
        <SectionLabel index="03">Live event stream</SectionLabel>
        <div style={{ marginTop: "var(--space-5)" }}>
          <EventStream events={events} state={state} limit={16} />
        </div>
      </section>

      <Divider />

      <section className="page-section--tight page-section">
        <div className="split">
          <div>
            <SectionLabel index="04">Signals after this run</SectionLabel>
            <div style={{ marginTop: "var(--space-5)" }}>
              <SignalFeed signals={signals.slice(0, 4)} loading={loading} error={error} />
            </div>
          </div>
          <div>
            <SectionLabel index="05">Selectivity</SectionLabel>
            <div style={{ marginTop: "var(--space-5)" }}>
              <SelectivityPipeline funnel={funnel} loading={loading} />
            </div>
          </div>
        </div>
      </section>
    </PageContainer>
  );
}

# Biotech Arbitrage Engine — Frontend

A **scientific radar**, not a dashboard. The interface exists to make one thing
legible: *a new hypothesis is emerging, here is what changed, why the system
noticed, and what evidence supports it.*

React + TypeScript + Vite. No scientific computation happens here — every
score, statistic and funnel number comes from the Python backend.

---

## Run it

```bash
# 1. backend (from the repository root)
python -m bio_arb.cli serve --port 8000

# 2. frontend
cd frontend
npm install
npm run dev            # http://localhost:5173
```

If the backend is on another port:

```bash
VITE_BACKEND_ORIGIN=http://127.0.0.1:8123 npm run dev
```

**Offline fallback** — runs the whole interface on deterministic local
fixtures, with no network at all:

```bash
VITE_DEMO_MODE=true npm run dev
```

Other commands:

```bash
npm run typecheck      # tsc --noEmit
npm run build          # tsc -b && vite build
npm run preview        # serve the production build
```

---

## Backend contract

Consumed through `src/services/`, which is the only layer that knows the
backend's field names:

```
GET  /signals?status=&limit=      list + the funnel that produced it
GET  /signals/:id                 one signal with its score breakdown
GET  /signals/:id/evidence        evidence records with real external ids
GET  /signals/:id/timeline        cumulative evidence over time
POST /signals/:id/feedback        { action: confirm | reject | uncertain }
GET  /funnel                      denominator + per-stage explanation
GET  /health                      component state
POST /demo/inject                 judge-driven evidence injection
WS   /events                      live event stream
```

`/api` is proxied to the backend by Vite in development, so the browser stays
on a single origin and the WebSocket upgrade works without CORS negotiation.

---

## Architecture

```
src/
├── app/            App shell, routes, ThemeProvider
├── components/
│   ├── layout/     AppShell, Navbar, PageContainer
│   ├── ui/         Button, ThemeToggle, SectionLabel, StatusBadge, Divider, Meter
│   ├── signals/    SignalCard, SignalScore, SignalMetrics, SignalFeed,
│   │               SelectivityPipeline, EventStream, SourceChips
│   ├── evidence/   EvidenceTimeline, EvidenceDetails, EvidenceNode,
│   │               EvidenceGraphPlaceholder
│   └── feedback/   FeedbackControls
├── pages/          HomePage (radar), SignalDetailPage, DemoPage
├── services/       api.ts (transport), signals.ts (mapping), websocket.ts
├── hooks/          useSignals, useSignal, useWebSocket, useTheme
├── types/          signal.ts, evidence.ts, events.ts
├── data/           mockData.ts — DEMO FIXTURES, clearly labelled
├── styles/         tokens.css, themes.css, global.css
└── three/          reserved slot for the WebGL evidence scene
```

### Rules the code follows

- **No raw palette colours in components.** Every colour is a semantic token
  (`--color-surface`, `--color-interactive`). Palette values appear only in
  `styles/themes.css`, which is why light and dark mode need zero
  component-level overrides.
- **WebSocket logic is centralised** in `services/websocket.ts` as a module
  singleton, subscribed to via `hooks/useWebSocket`. Components never open a
  socket, and mounting the hook several times does not open several sockets.
- **The UI never polls to fake liveness.** Polling belongs to the backend's
  ingestion layer. The frontend subscribes once and reacts.
- **Missing data is shown as missing.** The evidence inspector prints
  "Not available" rather than inventing an author or an institution.
- **Status is never rounded up.** `unknown` is a real source state and is
  displayed as such; a source is never labelled online unless it was observed.

---

## Typography

| Face | Role |
|---|---|
| **Fraunces** | hero and section headings, signal titles, editorial statements |
| **Inter** | body copy, buttons, navigation, descriptions |
| **JetBrains Mono** | labels, timestamps, scores, source types, event log |

---

## The Three.js slot

`src/three/` reserves the architectural space for the WebGL evidence scene.
`EvidenceScene` currently re-exports the 2D network, and takes identical props,
so swapping it in is a one-line change on the signal detail page.

The 2D network is not a placeholder in the throwaway sense: it draws the real
extracted graph — drug and disease poles, the genes the backend actually found
in their shared evidence, and the documents that mention them. See
`src/three/README.md` for what the 3D scene must and must not represent.

---

## Motion

Animation encodes information or it does not ship. What exists:

- graph edges draw once, representing a relationship appearing;
- a score flashes once when the backend reports a new value;
- new events slide into the log as they arrive;
- the live-status dot pulses only while genuinely connected.

There are no ambient particles, floating cards or infinite decorative loops,
and `prefers-reduced-motion` is respected globally.

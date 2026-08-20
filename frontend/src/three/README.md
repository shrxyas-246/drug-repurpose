# Three.js / React Three Fiber slot

This directory reserves the architectural space for the WebGL evidence scene.
It is intentionally empty of dependencies for now: the 2D network in
`components/evidence/EvidenceGraphPlaceholder.tsx` is the working MVP, and the
data flow must be correct before expensive visual complexity is added.

## Swapping it in

`EvidenceScene` takes the **same props** as the placeholder:

```tsx
interface EvidenceGraphProps {
  graph: EvidenceGraph | null;
  activeEvidenceId?: string | null;
  onSelectEvidence?: (evidenceId: string | null) => void;
  loading?: boolean;
}
```

So the signal detail page changes by one line:

```tsx
- <EvidenceGraphPlaceholder graph={graph} ... />
+ <EvidenceScene graph={graph} ... />
```

Install when you get there:

```bash
npm install three @react-three/fiber @react-three/drei
```

## What the scene must represent

The 3D view exists to show **state and change**, not to look futuristic:

- node creation as evidence arrives;
- edge creation when a relationship is extracted;
- highlighting of the signal's own path (drug → target → disease);
- temporal evolution driven by the evidence timeline;
- source type distinguished by the same `--color-source-*` tokens the rest of
  the UI uses.

Do **not** add ambient particles, orbiting shapes, or motion that encodes no
information. If an element does not correspond to a real evidence record or a
real state change, it does not belong in the scene.

## Constraints

- Must respect `prefers-reduced-motion`.
- Must degrade to the 2D placeholder if WebGL is unavailable.
- Must keep the container responsive (the parent sets the aspect ratio).
- Must read colours from CSS custom properties so both themes work.

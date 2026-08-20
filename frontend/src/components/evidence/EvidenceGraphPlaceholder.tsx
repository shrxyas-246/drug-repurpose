import { useMemo, useState } from "react";
import type { EvidenceGraph, GraphNode } from "@/types/evidence";
import "./evidence.css";

interface EvidenceGraphProps {
  graph: EvidenceGraph | null;
  /** Evidence id currently highlighted elsewhere on the page. */
  activeEvidenceId?: string | null;
  onSelectEvidence?: (evidenceId: string | null) => void;
  loading?: boolean;
}

const NODE_COLOR: Record<string, string> = {
  drug: "var(--color-node-drug)",
  disease: "var(--color-node-disease)",
  gene: "var(--color-node-gene)",
  pathway: "var(--color-node-pathway)",
  literature: "var(--color-source-literature)",
  preprint: "var(--color-source-preprint)",
  trial: "var(--color-source-trial)",
  patent: "var(--color-source-patent)",
  conference: "var(--color-node-evidence)",
  demo: "var(--color-source-demo)",
};

const LEGEND = [
  { kind: "drug", label: "Drug" },
  { kind: "gene", label: "Gene / target" },
  { kind: "disease", label: "Disease" },
  { kind: "literature", label: "Evidence" },
];

function radiusFor(kind: string): number {
  if (kind === "drug" || kind === "disease") return 3.2;
  if (kind === "gene" || kind === "pathway") return 2.2;
  return 1.6;
}

/**
 * 2D evidence network.
 *
 * This is the MVP occupant of the visualization slot. It draws the *real*
 * extracted relationships: the drug and disease poles, the genes the backend
 * actually found in their shared evidence, and the documents that mention
 * them. It is not a particle field.
 *
 * Labels are revealed on interaction rather than drawn permanently. Drawn
 * permanently they overlapped each other badly enough to bury the structure
 * they were meant to explain; hovering a node names it, and hovering an edge
 * names both of its endpoints so the relationship reads without clicking.
 *
 * `three/EvidenceScene.tsx` replaces this component without any other page
 * changes - same props, same container.
 */
export function EvidenceGraphPlaceholder({
  graph,
  activeEvidenceId = null,
  onSelectEvidence,
  loading = false,
}: EvidenceGraphProps) {
  const [hoveredNode, setHoveredNode] = useState<string | null>(null);
  const [hoveredEdge, setHoveredEdge] = useState<number | null>(null);

  const nodeById = useMemo(() => {
    const map = new Map<string, GraphNode>();
    graph?.nodes.forEach((node) => map.set(node.id, node));
    return map;
  }, [graph]);

  if (loading) {
    return (
      <section className="evidence-visualization" aria-busy="true">
        <div className="evidence-visualization__header">
          <span className="mono">Evidence network</span>
          <span className="mono">Loading…</span>
        </div>
      </section>
    );
  }

  if (!graph || graph.nodes.length === 0) {
    return (
      <section className="evidence-visualization">
        <div className="evidence-visualization__header">
          <span className="mono">Evidence network</span>
        </div>
        <div
          style={{
            display: "grid",
            placeItems: "center",
            height: "100%",
            color: "var(--color-text-muted)",
          }}
        >
          <p className="mono">No evidence graph available</p>
        </div>
      </section>
    );
  }

  // A node pinned from elsewhere (the timeline or the evidence list) stays
  // named, so cross-highlighting still explains itself without a hover.
  const pinnedNodeId = activeEvidenceId
    ? (graph.nodes.find((n) => n.evidenceId === activeEvidenceId)?.id ?? null)
    : null;

  const hoveredEdgeEnds =
    hoveredEdge !== null
      ? [graph.edges[hoveredEdge]?.from, graph.edges[hoveredEdge]?.to]
      : [];

  /** Which nodes should currently show their name. */
  const labelled = new Set<string>(
    [hoveredNode, pinnedNodeId, ...hoveredEdgeEnds].filter(Boolean) as string[],
  );

  const relationLabel =
    hoveredEdge !== null
      ? (() => {
          const edge = graph.edges[hoveredEdge];
          const from = nodeById.get(edge.from);
          const to = nodeById.get(edge.to);
          if (!from || !to) return "";
          const verb = edge.kind === "mentions" ? "mentions" : "linked to";
          return `${from.label} — ${verb} — ${to.label}`;
        })()
      : "";

  return (
    <section
      className="evidence-visualization"
      aria-label="Evidence network showing the drug, mechanistic targets, disease and supporting documents"
    >
      <div className="evidence-visualization__header">
        <span className="mono">Evidence network</span>
        {/* The header doubles as the relation readout on edge hover. */}
        <span className="mono">
          {relationLabel || `${graph.nodes.length} nodes`}
        </span>
      </div>

      <svg
        className="evidence-graph__svg"
        viewBox="0 0 100 100"
        preserveAspectRatio="xMidYMid meet"
        role="img"
        onMouseLeave={() => {
          setHoveredNode(null);
          setHoveredEdge(null);
        }}
      >
        {graph.edges.map((edge, index) => {
          const from = nodeById.get(edge.from);
          const to = nodeById.get(edge.to);
          if (!from || !to) return null;
          const isActive =
            hoveredEdge === index ||
            labelled.has(edge.from) ||
            labelled.has(edge.to);
          return (
            <g key={`${edge.from}-${edge.to}-${index}`}>
              <line
                className={`evidence-graph__edge evidence-graph__edge--draw${
                  isActive ? " evidence-graph__edge--active" : ""
                }`}
                x1={from.x}
                y1={from.y}
                x2={to.x}
                y2={to.y}
                style={{ animationDelay: `${index * 70}ms` }}
                strokeDasharray={edge.kind === "mentions" ? "2 2" : undefined}
              />
              {/* invisible, wider line so the edge is actually hoverable */}
              <line
                className="evidence-graph__edge-hit"
                x1={from.x}
                y1={from.y}
                x2={to.x}
                y2={to.y}
                onMouseEnter={() => setHoveredEdge(index)}
                onMouseLeave={() => setHoveredEdge(null)}
              >
                <title>{`${from.label} — ${
                  edge.kind === "mentions" ? "mentions" : "linked to"
                } — ${to.label}`}</title>
              </line>
            </g>
          );
        })}

        {graph.nodes.map((node) => {
          const isActive = labelled.has(node.id);
          const color = NODE_COLOR[node.kind] ?? "var(--color-node-evidence)";
          return (
            <g
              key={node.id}
              className={`evidence-graph__node${
                isActive ? " evidence-graph__node--active" : ""
              }`}
              onMouseEnter={() => {
                setHoveredNode(node.id);
                if (node.evidenceId) onSelectEvidence?.(node.evidenceId);
              }}
              onMouseLeave={() => setHoveredNode(null)}
              onFocus={() => setHoveredNode(node.id)}
              onBlur={() => setHoveredNode(null)}
              onClick={() => onSelectEvidence?.(node.evidenceId ?? null)}
              tabIndex={0}
              role="button"
              aria-label={`${node.kind}: ${node.label}`}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onSelectEvidence?.(node.evidenceId ?? null);
                }
              }}
            >
              <circle
                className="evidence-graph__node-shape"
                cx={node.x}
                cy={node.y}
                r={radiusFor(node.kind) * (isActive ? 1.35 : 1)}
                fill={color}
                opacity={isActive ? 1 : 0.85}
              />
              <text
                className={`evidence-graph__node-label${
                  isActive ? " evidence-graph__node-label--visible" : ""
                }`}
                x={node.x}
                y={node.y - radiusFor(node.kind) - 1.6}
                textAnchor="middle"
              >
                {node.label.length > 26
                  ? `${node.label.slice(0, 25)}…`
                  : node.label}
              </text>
            </g>
          );
        })}
      </svg>

      <div className="evidence-graph__legend">
        {LEGEND.map((item) => (
          <span key={item.kind} className="evidence-graph__legend-item">
            <span
              className="evidence-graph__legend-swatch"
              style={{ background: NODE_COLOR[item.kind] }}
            />
            {item.label}
          </span>
        ))}
      </div>

      <div className="evidence-graph__placeholder-note">
        <span className="mono">Hover a node or edge to name it</span>
      </div>
    </section>
  );
}

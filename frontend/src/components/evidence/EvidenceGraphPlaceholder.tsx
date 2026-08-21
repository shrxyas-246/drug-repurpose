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
 * It draws the *real* extracted relationships: the drug and disease poles, the
 * genes the backend actually found in their shared evidence, and the documents
 * that mention them. It is not a particle field.
 *
 * Two rules keep it readable on a small graph:
 *
 *  1. Highlighting is strictly first degree. Hovering a node lights that node,
 *     the edges incident to it, and the nodes at the other end of those edges -
 *     and stops. Previously the neighbours were treated as focused too, so
 *     their own edges lit up and a five-node graph highlighted almost itself.
 *  2. Labels are contextual. Nothing is named at rest; hovering a node names
 *     that node, hovering an edge names the relationship. There is no plate or
 *     box behind the text, only a hairline halo so it stays legible over an
 *     edge.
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

  /** Edge indices incident to each node - the first-degree adjacency. */
  const incident = useMemo(() => {
    const map = new Map<string, number[]>();
    graph?.edges.forEach((edge, index) => {
      for (const id of [edge.from, edge.to]) {
        const list = map.get(id) ?? [];
        list.push(index);
        map.set(id, list);
      }
    });
    return map;
  }, [graph]);

  if (loading) {
    return (
      <section className="evidence-visualization" aria-busy="true">
        <div className="evidence-graph__status mono">Loading evidence network…</div>
      </section>
    );
  }

  if (!graph || graph.nodes.length === 0) {
    return (
      <section className="evidence-visualization">
        <div className="evidence-graph__status mono">
          No evidence graph available
        </div>
      </section>
    );
  }

  // A node pinned from elsewhere (the timeline or the evidence list) is the
  // focus when nothing is hovered, so cross-highlighting still explains itself.
  const pinnedNodeId = activeEvidenceId
    ? (graph.nodes.find((n) => n.evidenceId === activeEvidenceId)?.id ?? null)
    : null;

  const focusNode = hoveredNode ?? pinnedNodeId;

  // FIRST DEGREE ONLY. The active edge set is exactly the edges touching the
  // focused node, or the single hovered edge - never the edges of a neighbour.
  const activeEdges = new Set<number>(
    hoveredEdge !== null
      ? [hoveredEdge]
      : focusNode
        ? (incident.get(focusNode) ?? [])
        : [],
  );

  // Neighbours are drawn as connected, but they are not focus: their own
  // edges stay quiet, which is what stops the highlight spreading outward.
  const neighbours = new Set<string>();
  activeEdges.forEach((index) => {
    const edge = graph.edges[index];
    if (!edge) return;
    neighbours.add(edge.from);
    neighbours.add(edge.to);
  });

  /** Which nodes show their name: the focus, and the ends of a hovered edge. */
  const labelled = new Set<string>();
  if (focusNode) labelled.add(focusNode);
  if (hoveredEdge !== null) {
    const edge = graph.edges[hoveredEdge];
    if (edge) {
      labelled.add(edge.from);
      labelled.add(edge.to);
    }
  }

  const relationLabel =
    hoveredEdge !== null
      ? (() => {
          const edge = graph.edges[hoveredEdge];
          const from = nodeById.get(edge?.from ?? "");
          const to = nodeById.get(edge?.to ?? "");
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
          const isActive = activeEdges.has(index);
          const dimmed = activeEdges.size > 0 && !isActive;
          return (
            <g key={`${edge.from}-${edge.to}-${index}`}>
              <line
                className={`evidence-graph__edge evidence-graph__edge--draw${
                  isActive ? " evidence-graph__edge--active" : ""
                }${dimmed ? " evidence-graph__edge--dim" : ""}`}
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
          const isFocus = focusNode === node.id;
          const isNeighbour = neighbours.has(node.id) && !isFocus;
          const dimmed = activeEdges.size > 0 && !isFocus && !isNeighbour;
          const color = NODE_COLOR[node.kind] ?? "var(--color-node-evidence)";
          return (
            <g
              key={node.id}
              className="evidence-graph__node"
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
                r={radiusFor(node.kind) * (isFocus ? 1.35 : 1)}
                fill={color}
                opacity={dimmed ? 0.3 : isFocus ? 1 : 0.85}
              />
              <text
                className={`evidence-graph__node-label${
                  labelled.has(node.id)
                    ? " evidence-graph__node-label--visible"
                    : ""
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

      {/* The relationship readout appears only while an edge is hovered, and
          only names that one relationship. It is not a standing list of the
          graph's contents. */}
      {relationLabel && (
        <div className="evidence-graph__relation mono" role="status">
          {relationLabel}
        </div>
      )}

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
    </section>
  );
}

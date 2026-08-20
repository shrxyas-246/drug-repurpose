/** Evidence contracts. Provenance is never optional in spirit: if the backend
 *  has no value the UI shows "Not available" rather than inventing one. */

import type { SourceType } from "./signal";

export type Stance = "supporting" | "neutral" | "contradicting";

export interface EvidenceEntities {
  drugs: string[];
  diseases: string[];
  genes: string[];
  proteins: string[];
  pathways: string[];
}

export interface Evidence {
  id: string;
  sourceType: SourceType;
  /** Real external identifier: PMID, DOI, NCT id. */
  sourceId: string;
  title: string;
  abstract: string;
  publishedAt: string;
  venue: string;
  authors: string[];
  institutions: string[];
  url: string;
  entities: EvidenceEntities;
  stance?: Stance;
  meta: Record<string, unknown>;
}

export interface TimelinePoint {
  at: string;
  cumulativeEvidence: number;
  sourceType: SourceType;
  title: string;
  url: string;
  evidenceId: string;
}

/** Node kinds the evidence graph can draw. */
export type GraphNodeKind =
  | "drug"
  | "disease"
  | "gene"
  | "pathway"
  | "literature"
  | "preprint"
  | "trial"
  | "patent"
  | "conference"
  | "demo";

export interface GraphNode {
  id: string;
  label: string;
  kind: GraphNodeKind;
  /** Present when the node is an evidence document rather than an entity. */
  evidenceId?: string;
  x: number;
  y: number;
}

export interface GraphEdge {
  from: string;
  to: string;
  kind: "mentions" | "relates";
}

export interface EvidenceGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

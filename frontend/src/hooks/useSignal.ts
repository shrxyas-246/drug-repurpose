import { useCallback, useEffect, useState } from "react";
import {
  buildEvidenceGraph,
  fetchEvidence,
  fetchSignal,
  fetchTimeline,
} from "@/services/signals";
import type { Evidence, EvidenceGraph, TimelinePoint } from "@/types/evidence";
import type { FeedbackEntry, Signal } from "@/types/signal";

interface State {
  signal: Signal | null;
  evidence: Evidence[];
  timeline: TimelinePoint[];
  graph: EvidenceGraph | null;
  feedback: FeedbackEntry[];
  loading: boolean;
  error: string | null;
}

const initial: State = {
  signal: null,
  evidence: [],
  timeline: [],
  graph: null,
  feedback: [],
  loading: true,
  error: null,
};

/** Loads one signal with its evidence, timeline and derived graph. */
export function useSignal(id: string | undefined) {
  const [state, setState] = useState<State>(initial);

  const load = useCallback(async () => {
    if (!id) return;
    setState((prev) => ({ ...prev, loading: true, error: null }));
    try {
      const { signal, feedback } = await fetchSignal(id);
      // Evidence and timeline are independent; a failure in one should not
      // blank the page, so they settle rather than reject.
      const [evidenceResult, timelineResult] = await Promise.allSettled([
        fetchEvidence(id),
        fetchTimeline(id),
      ]);
      const evidence =
        evidenceResult.status === "fulfilled" ? evidenceResult.value : [];
      const timeline =
        timelineResult.status === "fulfilled" ? timelineResult.value : [];

      setState({
        signal,
        evidence,
        timeline,
        graph: buildEvidenceGraph(signal, evidence),
        feedback,
        loading: false,
        error: null,
      });
    } catch (error) {
      setState({
        ...initial,
        loading: false,
        error: error instanceof Error ? error.message : "Unable to load signal",
      });
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  return { ...state, reload: load };
}

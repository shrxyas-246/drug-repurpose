import { useCallback, useEffect, useState } from "react";
import { fetchSignals } from "@/services/signals";
import type { Funnel, RunInfo, Signal } from "@/types/signal";

interface State {
  signals: Signal[];
  funnel: Funnel | null;
  run: RunInfo | null;
  disclaimer: string;
  loading: boolean;
  error: string | null;
}

const initial: State = {
  signals: [],
  funnel: null,
  run: null,
  disclaimer: "",
  loading: true,
  error: null,
};

export function useSignals(status: string = "surfaced", limit = 50) {
  const [state, setState] = useState<State>(initial);

  const load = useCallback(async () => {
    setState((prev) => ({ ...prev, loading: true, error: null }));
    try {
      const data = await fetchSignals(status, limit);
      setState({
        signals: data.signals,
        funnel: data.funnel,
        run: data.run,
        disclaimer: data.disclaimer,
        loading: false,
        error: null,
      });
    } catch (error) {
      setState({
        ...initial,
        loading: false,
        error: error instanceof Error ? error.message : "Unable to load signals",
      });
    }
  }, [status, limit]);

  useEffect(() => {
    void load();
  }, [load]);

  return { ...state, reload: load };
}

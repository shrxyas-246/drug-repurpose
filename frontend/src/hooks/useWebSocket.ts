import { useEffect, useMemo, useState } from "react";
import { eventStream } from "@/services/websocket";
import type { ConnectionState, LiveEvent } from "@/types/events";

export interface TimestampedEvent {
  event: LiveEvent;
  receivedAt: Date;
  key: string;
}

/**
 * Subscribe to the live event stream.
 *
 * The stream itself is a module singleton, so mounting this hook in several
 * components does not open several sockets.
 */
export function useWebSocket(bufferSize = 40) {
  const [events, setEvents] = useState<TimestampedEvent[]>([]);
  const [state, setState] = useState<ConnectionState>(
    eventStream.connectionState,
  );

  useEffect(() => {
    eventStream.start();
    let counter = 0;

    const offEvent = eventStream.onEvent((event) => {
      counter += 1;
      const entry: TimestampedEvent = {
        event,
        receivedAt: new Date(),
        key: `${event.type}-${Date.now()}-${counter}`,
      };
      setEvents((prev) => [entry, ...prev].slice(0, bufferSize));
    });
    const offState = eventStream.onState(setState);

    return () => {
      offEvent();
      offState();
    };
  }, [bufferSize]);

  const lastSignalEvent = useMemo(
    () =>
      events.find(
        (e) =>
          e.event.type === "SIGNAL_SURFACED" || e.event.type === "SIGNAL_UPDATED",
      ) ?? null,
    [events],
  );

  return { events, state, lastSignalEvent, clear: () => setEvents([]) };
}

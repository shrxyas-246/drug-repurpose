/**
 * Live event stream.
 *
 * All WebSocket logic lives here. Components never open a socket; they
 * subscribe through hooks/useWebSocket.
 *
 * Two behaviours matter for a live demo:
 *  - reconnect with backoff, so a backend restart mid-presentation recovers
 *    on its own rather than needing a page refresh;
 *  - in DEMO_MODE, a mock adapter emits the *same* event contract on a
 *    deterministic schedule, so the offline fallback exercises the identical
 *    frontend code path.
 */

import { DEMO_MODE, websocketUrl } from "./api";
import type { ConnectionState, LiveEvent } from "@/types/events";

type EventListener = (event: LiveEvent) => void;
type StateListener = (state: ConnectionState) => void;

const MAX_BACKOFF_MS = 15_000;

class EventStream {
  private socket: WebSocket | null = null;
  private eventListeners = new Set<EventListener>();
  private stateListeners = new Set<StateListener>();
  private reconnectAttempts = 0;
  private reconnectTimer: number | null = null;
  private demoTimer: number | null = null;
  private started = false;
  private state: ConnectionState = "closed";

  onEvent(listener: EventListener): () => void {
    this.eventListeners.add(listener);
    return () => this.eventListeners.delete(listener);
  }

  onState(listener: StateListener): () => void {
    this.stateListeners.add(listener);
    listener(this.state);
    return () => this.stateListeners.delete(listener);
  }

  get connectionState(): ConnectionState {
    return this.state;
  }

  start(): void {
    if (this.started) return;
    this.started = true;
    if (DEMO_MODE) this.startDemoStream();
    else this.connect();
  }

  stop(): void {
    this.started = false;
    if (this.reconnectTimer) window.clearTimeout(this.reconnectTimer);
    if (this.demoTimer) window.clearInterval(this.demoTimer);
    this.socket?.close();
    this.socket = null;
    this.setState("closed");
  }

  /** Push an event into the stream locally (used by demo injection echo). */
  publishLocal(event: LiveEvent): void {
    this.emit(event);
  }

  private setState(state: ConnectionState): void {
    this.state = state;
    this.stateListeners.forEach((listener) => listener(state));
  }

  private emit(event: LiveEvent): void {
    this.eventListeners.forEach((listener) => listener(event));
  }

  private connect(): void {
    if (!this.started) return;
    this.setState("connecting");
    try {
      const socket = new WebSocket(websocketUrl());
      this.socket = socket;

      socket.onopen = () => {
        this.reconnectAttempts = 0;
        this.setState("open");
      };

      socket.onmessage = (message) => {
        try {
          const parsed = JSON.parse(message.data) as LiveEvent;
          if (parsed && typeof parsed.type === "string") this.emit(parsed);
        } catch {
          /* a malformed frame must not tear down the stream */
        }
      };

      socket.onclose = () => {
        this.socket = null;
        this.setState("closed");
        this.scheduleReconnect();
      };

      socket.onerror = () => socket.close();
    } catch {
      this.scheduleReconnect();
    }
  }

  private scheduleReconnect(): void {
    if (!this.started) return;
    // Exponential backoff, capped: a backend that is down for the whole demo
    // must not turn into a request flood.
    const delay = Math.min(
      MAX_BACKOFF_MS,
      1_000 * 2 ** Math.min(this.reconnectAttempts, 4),
    );
    this.reconnectAttempts += 1;
    this.reconnectTimer = window.setTimeout(() => this.connect(), delay);
  }

  /* ---------------------------------------------------------- demo mode -- */

  private startDemoStream(): void {
    this.setState("demo");
    const script: LiveEvent[] = [
      {
        type: "EVIDENCE_INGESTED",
        at: new Date().toISOString(),
        documents: 3,
        per_source: { literature: 2, trial: 1 },
      },
      { type: "ENTITY_NORMALIZED", at: new Date().toISOString(), documents: 3 },
      { type: "CANDIDATE_CREATED", at: new Date().toISOString(), pairs: 14 },
    ];
    let index = 0;
    this.demoTimer = window.setInterval(() => {
      const next = script[index % script.length];
      this.emit({ ...next, at: new Date().toISOString() });
      index += 1;
    }, 9_000);
  }
}

export const eventStream = new EventStream();

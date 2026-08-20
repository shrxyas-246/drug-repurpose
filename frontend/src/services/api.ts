/**
 * HTTP transport.
 *
 * One place that knows the base URL, the timeout and the error shape. Nothing
 * above this layer touches `fetch`.
 */

const API_BASE = import.meta.env.VITE_API_BASE ?? "/api";

export const DEMO_MODE =
  (import.meta.env.VITE_DEMO_MODE ?? "false").toLowerCase() === "true";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly path: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

interface RequestOptions {
  method?: "GET" | "POST";
  body?: unknown;
  timeoutMs?: number;
  signal?: AbortSignal;
}

export async function request<T>(
  path: string,
  { method = "GET", body, timeoutMs = 20_000, signal }: RequestOptions = {},
): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);

  // Caller-supplied cancellation (component unmount) must also abort.
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener("abort", () => controller.abort(), { once: true });
  }

  try {
    const response = await fetch(`${API_BASE}${path}`, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });

    if (!response.ok) {
      let detail = response.statusText;
      try {
        const payload = await response.json();
        detail = payload?.detail ?? detail;
      } catch {
        /* body was not JSON; the status text is the best we have */
      }
      throw new ApiError(detail, response.status, path);
    }
    return (await response.json()) as T;
  } finally {
    window.clearTimeout(timer);
  }
}

/** Absolute WebSocket URL for the live event stream. */
export function websocketUrl(): string {
  const path = import.meta.env.VITE_WS_PATH ?? "/events";
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}${path}`;
}

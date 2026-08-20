import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

// The backend runs on :8000 by default (python -m bio_arb.cli serve).
// Proxying keeps the browser on one origin, so no CORS negotiation and the
// WebSocket upgrade works through the same host during the demo.
const BACKEND = process.env.VITE_BACKEND_ORIGIN ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@": path.resolve(__dirname, "src") },
  },
  server: {
    port: 5173,
    // Bind every interface. Vite otherwise binds IPv6 only on Windows, so
    // http://127.0.0.1:5173 is refused while http://localhost:5173 works -
    // exactly the kind of surprise a live demo does not need.
    host: true,
    proxy: {
      "/api": {
        target: BACKEND,
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api/, ""),
      },
      "/events": { target: BACKEND, ws: true, changeOrigin: true },
    },
  },
});

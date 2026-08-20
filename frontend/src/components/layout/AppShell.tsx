import type { ReactNode } from "react";
import { Navbar } from "./Navbar";
import { DEMO_MODE } from "@/services/api";
import "./layout.css";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="app-shell">
      <Navbar />
      <main className="app-shell__main">{children}</main>
      <footer className="footer">
        <div className="footer__inner">
          <p className="footer__disclaimer">
            Signal scores are triage rankings for expert review — not
            probabilities, not clinical recommendations, and not medical advice.
          </p>
          <span className="mono">
            {DEMO_MODE ? "Demo fixtures" : "Live backend"} · Denominator always shown
          </span>
        </div>
      </footer>
    </div>
  );
}

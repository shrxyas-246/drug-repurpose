import { NavLink } from "react-router-dom";
import { ThemeToggle } from "@/components/ui/ThemeToggle";
import { StatusBadge } from "@/components/ui/StatusBadge";
import type { BadgeStatus } from "@/components/ui/StatusBadge";
import { useWebSocket } from "@/hooks/useWebSocket";
import { formatSynced, useLastSynced } from "@/hooks/useLastSynced";
import "./layout.css";

const LINKS = [
  { to: "/", label: "Signals", end: true },
  { to: "/demo", label: "Live Demo", end: false },
];

/** Maps the socket state onto an honest badge state. */
function connectionBadge(state: string): { status: BadgeStatus; label: string } {
  switch (state) {
    case "open":
      return { status: "online", label: "Live stream" };
    case "connecting":
      return { status: "degraded", label: "Connecting" };
    case "demo":
      return { status: "degraded", label: "Demo fixtures" };
    default:
      return { status: "offline", label: "Stream offline" };
  }
}

export function Navbar() {
  const { state } = useWebSocket();
  const badge = connectionBadge(state);
  // The stored time of the last successful corpus change - not a clock read,
  // and not moved by a check that failed.
  const sync = useLastSynced();

  return (
    <header className="navbar">
      <div className="navbar__inner">
        <div className="navbar__brand">
          <NavLink to="/" className="navbar__mark">
            Bio<em>B</em>erg
          </NavLink>
          <span className="mono navbar__brand-sub">
            A real-time biotech arbitrage engine
          </span>
        </div>

        <nav className="navbar__nav" aria-label="Primary">
          {LINKS.map((link) => (
            <NavLink
              key={link.to}
              to={link.to}
              end={link.end}
              className={({ isActive }) =>
                `navbar__link${isActive ? " navbar__link--active" : ""}`
              }
            >
              {link.label}
            </NavLink>
          ))}
        </nav>

        <div className="navbar__right">
          <span
            className={`navbar__sync${sync.error ? " navbar__sync--stale" : ""}`}
            title={
              sync.error
                ? `Last successful sync: ${formatSynced(sync.lastSyncedAt)} · latest check failed: ${sync.error}`
                : `Newest run recorded in the database (${sync.corpusVersion || "no corpus"})`
            }
          >
            <span className="mono navbar__sync-label">
              {sync.checking && sync.lastSyncedAt === null
                ? "Checking sync"
                : sync.error
                  ? "Last synced (stale)"
                  : "Last synced"}
            </span>
            <span className="mono navbar__sync-value">
              {formatSynced(sync.lastSyncedAt)}
            </span>
          </span>
          <span className="navbar__connection">
            <StatusBadge status={badge.status} label={badge.label} />
          </span>
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}

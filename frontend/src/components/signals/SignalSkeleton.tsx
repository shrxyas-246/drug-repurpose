import "./controls.css";

/**
 * Card-shaped placeholder.
 *
 * The grid matches SignalCard exactly so replacing skeletons with real cards
 * does not shift the layout under the reader's eye.
 */
export function SignalSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div aria-hidden="true">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="signal-skeleton">
          <div className="skeleton" style={{ height: 14, width: 22 }} />
          <div>
            <div
              className="skeleton"
              style={{ height: 12, width: 200, marginBottom: 14 }}
            />
            <div
              className="skeleton"
              style={{ height: 30, width: "62%", marginBottom: 16 }}
            />
            <div style={{ display: "flex", gap: 24 }}>
              {[64, 56, 72, 60].map((w, j) => (
                <div key={j}>
                  <div
                    className="skeleton"
                    style={{ height: 18, width: w, marginBottom: 6 }}
                  />
                  <div className="skeleton" style={{ height: 9, width: w - 16 }} />
                </div>
              ))}
            </div>
          </div>
          <div className="skeleton" style={{ height: 28, width: 96 }} />
        </div>
      ))}
    </div>
  );
}

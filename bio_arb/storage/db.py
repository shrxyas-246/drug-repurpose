"""Scientific state, persisted.

Run state (runs, evidence, signals, feedback) lives in SQLite: every query it
serves is a lookup or a small ranked scan, and all access is funnelled through
this one module, so moving it to PostgreSQL means rewriting `Store` and nothing
else. The indication reference is separate and already dual-backend - see
storage/reference_db.py, which speaks PostgreSQL when a DSN is configured.

The schema keeps three things a demo has to be able to show:
  * the run and its funnel, so the denominator is stored alongside the results
    rather than recomputed for the slide;
  * every signal *including the suppressed ones*, with the reason;
  * the evidence each signal rests on, by real external id.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from ..config import SETTINGS
from ..models import Evidence, Feedback, Signal

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id      TEXT PRIMARY KEY,
    as_of       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    funnel      TEXT NOT NULL,
    settings    TEXT NOT NULL,
    notes       TEXT NOT NULL DEFAULT '',
    metrics     TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS evidence (
    evidence_id  TEXT PRIMARY KEY,
    source_type  TEXT NOT NULL,
    source_id    TEXT NOT NULL,
    title        TEXT NOT NULL,
    abstract     TEXT NOT NULL,
    published_at TEXT NOT NULL,
    url          TEXT NOT NULL DEFAULT '',
    venue        TEXT NOT NULL DEFAULT '',
    payload      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_published ON evidence(published_at);

CREATE TABLE IF NOT EXISTS signals (
    signal_id       TEXT NOT NULL,
    run_id          TEXT NOT NULL,
    drug_id         TEXT NOT NULL,
    drug            TEXT NOT NULL,
    disease_id      TEXT NOT NULL,
    disease         TEXT NOT NULL,
    score           REAL NOT NULL,
    status          TEXT NOT NULL,
    first_seen_at   TEXT NOT NULL,
    last_updated_at TEXT NOT NULL,
    payload         TEXT NOT NULL,
    PRIMARY KEY (signal_id, run_id)
);
CREATE INDEX IF NOT EXISTS idx_signals_score ON signals(status, score DESC);

CREATE TABLE IF NOT EXISTS signal_evidence (
    signal_id   TEXT NOT NULL,
    run_id      TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    PRIMARY KEY (signal_id, run_id, evidence_id)
);

CREATE TABLE IF NOT EXISTS feedback (
    feedback_id TEXT PRIMARY KEY,
    signal_id   TEXT NOT NULL,
    action      TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_signal ON feedback(signal_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = str(path or SETTINGS.db_path)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        """Additive migrations for databases created by an earlier version."""
        existing = {
            row["name"] for row in self.conn.execute("PRAGMA table_info(runs)")
        }
        if "metrics" not in existing:
            self.conn.execute(
                "ALTER TABLE runs ADD COLUMN metrics TEXT NOT NULL DEFAULT '{}'"
            )

    # ---------------------------------------------------------------- write --

    def save_run(self, result, evidence: Iterable[Evidence]) -> str:
        run_id = str(uuid.uuid4())
        cur = self.conn.cursor()
        cur.execute(
            "INSERT INTO runs (run_id, as_of, created_at, funnel, settings, notes,"
            " metrics) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                result.as_of.isoformat(),
                _now(),
                json.dumps(result.funnel.to_json()),
                json.dumps(result.settings_snapshot),
                json.dumps(result.notes),
                json.dumps(getattr(result, "suppression_metrics", {})),
            ),
        )
        for ev in evidence:
            self._insert_evidence(cur, ev)
        for sig in result.all_signals:
            self._insert_signal(cur, run_id, sig)
        self.conn.commit()
        return run_id

    def _insert_evidence(self, cur: sqlite3.Cursor, ev: Evidence) -> None:
        cur.execute(
            "INSERT OR REPLACE INTO evidence"
            " (evidence_id, source_type, source_id, title, abstract, published_at,"
            "  url, venue, payload) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ev.evidence_id,
                ev.source_type.value,
                ev.source_id,
                ev.title,
                ev.abstract,
                ev.published_at.isoformat(),
                ev.url,
                ev.venue,
                json.dumps(ev.to_json()),
            ),
        )

    def _insert_signal(self, cur: sqlite3.Cursor, run_id: str, sig: Signal) -> None:
        cur.execute(
            "INSERT OR REPLACE INTO signals"
            " (signal_id, run_id, drug_id, drug, disease_id, disease, score, status,"
            "  first_seen_at, last_updated_at, payload)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                sig.signal_id,
                run_id,
                sig.drug.id,
                sig.drug.name,
                sig.disease.id,
                sig.disease.name,
                sig.score,
                sig.status.value,
                sig.first_seen_at.isoformat(),
                sig.last_updated_at.isoformat(),
                json.dumps(sig.to_json()),
            ),
        )
        cur.executemany(
            "INSERT OR REPLACE INTO signal_evidence (signal_id, run_id, evidence_id)"
            " VALUES (?, ?, ?)",
            [(sig.signal_id, run_id, eid) for eid in sig.evidence_ids],
        )

    def save_feedback(self, signal_id: str, action: Feedback, note: str = "") -> str:
        fid = str(uuid.uuid4())
        self.conn.execute(
            "INSERT INTO feedback (feedback_id, signal_id, action, note, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (fid, signal_id, action.value, note, _now()),
        )
        self.conn.commit()
        return fid

    # ----------------------------------------------------------------- read --

    def latest_run(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM runs ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return {
            "run_id": row["run_id"],
            "as_of": row["as_of"],
            "created_at": row["created_at"],
            "funnel": json.loads(row["funnel"]),
            "notes": json.loads(row["notes"]),
            "metrics": json.loads(row["metrics"] or "{}"),
        }

    # Sort keys the API is allowed to order by. Whitelisted rather than
    # interpolated, because these go straight into SQL.
    SORTS = {
        "score": "score DESC",
        "score_asc": "score ASC",
        "recent": "last_updated_at DESC",
        "oldest": "last_updated_at ASC",
        "first_seen": "first_seen_at DESC",
    }

    def _signal_query(
        self,
        run_id: str,
        status: str | None,
        query: str | None,
        source_types: Sequence[str] | None,
        min_score: float | None,
        max_score: float | None,
        min_enrichment: float | None,
        since: str | None,
        until: str | None,
    ) -> tuple[str, list[Any]]:
        """Build the shared WHERE clause for both the page and its total.

        One builder means the count and the rows can never disagree - a
        mismatch there is what produces phantom pages.
        """
        sql = " FROM signals WHERE run_id = ?"
        params: list[Any] = [run_id]

        if status:
            sql += " AND status = ?"
            params.append(status)

        if query:
            # Drug and disease names are columns, so this stays an index-free
            # but cheap scan rather than a JSON walk.
            sql += " AND (LOWER(drug) LIKE ? OR LOWER(disease) LIKE ?)"
            like = f"%{query.strip().lower()}%"
            params += [like, like]

        for source in source_types or ():
            # A signal matches only if it carries every requested source type.
            sql += (
                " AND EXISTS (SELECT 1 FROM json_each(signals.payload, '$.source_types')"
                " WHERE value = ?)"
            )
            params.append(source)

        if min_score is not None:
            sql += " AND score >= ?"
            params.append(min_score)
        if max_score is not None:
            sql += " AND score <= ?"
            params.append(max_score)

        if min_enrichment is not None:
            # NULL enrichment means the pair was never tested; excluded when an
            # enrichment floor is requested rather than treated as zero.
            sql += (
                " AND json_extract(signals.payload, '$.enrichment') IS NOT NULL"
                " AND json_extract(signals.payload, '$.enrichment') >= ?"
            )
            params.append(min_enrichment)

        # Time range works on last_updated_at: "when did this signal last move",
        # which is the question the range control actually asks.
        if since:
            sql += " AND last_updated_at >= ?"
            params.append(since)
        if until:
            sql += " AND last_updated_at <= ?"
            params.append(until)

        return sql, params

    def signals(
        self,
        status: str | None = "surfaced",
        limit: int = 50,
        offset: int = 0,
        run_id: str | None = None,
        query: str | None = None,
        source_types: Sequence[str] | None = None,
        min_score: float | None = None,
        max_score: float | None = None,
        min_enrichment: float | None = None,
        since: str | None = None,
        until: str | None = None,
        sort: str = "score",
    ) -> tuple[list[dict[str, Any]], int]:
        """One page of signals plus the total matching the same filters."""
        if run_id is None:
            latest = self.latest_run()
            run_id = latest["run_id"] if latest else ""

        where, params = self._signal_query(
            run_id, status, query, source_types, min_score, max_score,
            min_enrichment, since, until,
        )

        total = self.conn.execute(f"SELECT COUNT(*){where}", params).fetchone()[0]

        order = self.SORTS.get(sort, self.SORTS["score"])
        rows = self.conn.execute(
            f"SELECT payload{where} ORDER BY {order} LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )
        return [json.loads(r["payload"]) for r in rows], total

    def signal_facets(self, run_id: str | None = None) -> dict[str, Any]:
        """Filter options derived from the data actually present in this run.

        The filter modal is built from this, so it can never offer a filter the
        backend cannot honour.
        """
        if run_id is None:
            latest = self.latest_run()
            run_id = latest["run_id"] if latest else ""

        statuses = {
            r["status"]: r["n"]
            for r in self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM signals WHERE run_id = ?"
                " GROUP BY status ORDER BY n DESC",
                (run_id,),
            )
        }
        sources = {
            r["value"]: r["n"]
            for r in self.conn.execute(
                "SELECT value, COUNT(*) AS n FROM signals,"
                " json_each(signals.payload, '$.source_types')"
                " WHERE run_id = ? GROUP BY value ORDER BY n DESC",
                (run_id,),
            )
        }
        bounds = self.conn.execute(
            "SELECT MIN(score), MAX(score), MIN(last_updated_at), MAX(last_updated_at)"
            " FROM signals WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        return {
            "run_id": run_id,
            "statuses": statuses,
            "source_types": sources,
            "score_min": bounds[0] if bounds and bounds[0] is not None else 0,
            "score_max": bounds[1] if bounds and bounds[1] is not None else 100,
            "updated_min": bounds[2] if bounds else None,
            "updated_max": bounds[3] if bounds else None,
            "total": sum(statuses.values()),
        }

    def signal(self, signal_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT payload FROM signals WHERE signal_id = ?"
            " ORDER BY last_updated_at DESC LIMIT 1",
            (signal_id,),
        ).fetchone()
        return json.loads(row["payload"]) if row else None

    def signal_evidence(self, signal_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT e.payload FROM evidence e"
            " JOIN signal_evidence se ON se.evidence_id = e.evidence_id"
            " WHERE se.signal_id = ?"
            " ORDER BY e.published_at ASC",
            (signal_id,),
        )
        return [json.loads(r["payload"]) for r in rows]

    def timeline(self, signal_id: str) -> list[dict[str, Any]]:
        """Evidence accumulation over time - what the UI draws as the velocity."""
        out = []
        running = 0
        for ev in self.signal_evidence(signal_id):
            running += 1
            out.append(
                {
                    "at": ev["published_at"],
                    "cumulative_evidence": running,
                    "source_type": ev["source_type"],
                    "title": ev["title"],
                    "url": ev["url"],
                    "evidence_id": ev["evidence_id"],
                }
            )
        return out

    def feedback_for(self, signal_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT feedback_id, action, note, created_at FROM feedback"
            " WHERE signal_id = ? ORDER BY created_at DESC",
            (signal_id,),
        )
        return [dict(r) for r in rows]

    def feedback_summary(self) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT action, COUNT(*) AS n FROM feedback GROUP BY action"
        )
        return {r["action"]: r["n"] for r in rows}

    def counts(self) -> dict[str, int]:
        out = {}
        for table in ("runs", "evidence", "signals", "feedback"):
            out[table] = self.conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
        return out

    def close(self) -> None:
        self.conn.close()

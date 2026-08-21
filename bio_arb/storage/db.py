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

Two derived tables sit on top of those facts:

  signal_current    the corpus view - for each signal, the row from the most
                    recent run that produced it. Queries read this rather than
                    "the latest run", because a scan only touches the pairs its
                    watchlist reaches; scoping the whole feed to one run is what
                    made a multi-thousand-signal corpus look like a handful of
                    rows.
  signal_attribute  the filter directory - every filterable fact the pipeline
                    already extracted (genes, MeSH terms, chemicals, venues,
                    institutions, trial phase and status), keyed by signal.

Both are *derived*: they are rebuilt from runs/signals/evidence and contain no
information that was not already stored. Nothing here invents a value.
"""
from __future__ import annotations

import json
import sqlite3
import threading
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
CREATE INDEX IF NOT EXISTS idx_signal_evidence_signal ON signal_evidence(signal_id);

CREATE TABLE IF NOT EXISTS feedback (
    feedback_id TEXT PRIMARY KEY,
    signal_id   TEXT NOT NULL,
    action      TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_signal ON feedback(signal_id);

-- ---------------------------------------------------------------- derived --

CREATE TABLE IF NOT EXISTS signal_current (
    signal_id             TEXT PRIMARY KEY,
    run_id                TEXT NOT NULL,
    run_created_at        TEXT NOT NULL,
    drug_id               TEXT NOT NULL DEFAULT '',
    drug                  TEXT NOT NULL DEFAULT '',
    disease_id            TEXT NOT NULL DEFAULT '',
    disease               TEXT NOT NULL DEFAULT '',
    score                 REAL NOT NULL DEFAULT 0,
    status                TEXT NOT NULL DEFAULT '',
    first_seen_at         TEXT NOT NULL DEFAULT '',
    last_updated_at       TEXT NOT NULL DEFAULT '',
    novelty               REAL NOT NULL DEFAULT 0,
    biological_relevance  REAL NOT NULL DEFAULT 0,
    evidence_diversity    REAL NOT NULL DEFAULT 0,
    recency_velocity      REAL NOT NULL DEFAULT 0,
    clinical_momentum     REAL NOT NULL DEFAULT 0,
    contradiction_penalty REAL NOT NULL DEFAULT 0,
    enrichment            REAL,
    enrichment_q          REAL,
    evidence_growth       REAL NOT NULL DEFAULT 0,
    n_evidence            INTEGER NOT NULL DEFAULT 0,
    n_source_types        INTEGER NOT NULL DEFAULT 0,
    max_phase_rank        INTEGER NOT NULL DEFAULT 0,
    max_citations         INTEGER NOT NULL DEFAULT 0,
    total_enrollment      INTEGER NOT NULL DEFAULT 0,
    search_text           TEXT NOT NULL DEFAULT '',
    payload               TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_current_status_score
    ON signal_current(status, score DESC);
CREATE INDEX IF NOT EXISTS idx_current_updated
    ON signal_current(last_updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_current_first_seen
    ON signal_current(first_seen_at DESC);

CREATE TABLE IF NOT EXISTS signal_attribute (
    signal_id TEXT NOT NULL,
    kind      TEXT NOT NULL,
    value     TEXT NOT NULL,
    PRIMARY KEY (signal_id, kind, value)
);
CREATE INDEX IF NOT EXISTS idx_attr_kind_value ON signal_attribute(kind, value);

CREATE TABLE IF NOT EXISTS store_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------------------
# The filter directory.
#
# Every entry names a `kind` in signal_attribute and says where that kind comes
# from. Nothing may be added here that the pipeline does not already extract:
# the modal is built from this, and a category with no rows is simply not
# offered rather than shown empty.
# ---------------------------------------------------------------------------

ATTRIBUTE_KINDS: dict[str, dict[str, str]] = {
    "drug":         {"label": "Drug",                 "group": "Therapeutic",
                     "source": "normalized drug entity (RxNorm)"},
    "drug_id":      {"label": "Drug identifier",      "group": "Therapeutic",
                     "source": "RxNorm concept id"},
    "disease":      {"label": "Disease / indication", "group": "Indication",
                     "source": "normalized disease entity (MONDO)"},
    "disease_id":   {"label": "Disease identifier",   "group": "Indication",
                     "source": "MONDO id"},
    "gene":         {"label": "Gene / target",        "group": "Mechanism",
                     "source": "genes extracted from the pair's evidence"},
    "protein":      {"label": "Protein",              "group": "Mechanism",
                     "source": "proteins extracted from the pair's evidence"},
    "pathway":      {"label": "Pathway",              "group": "Mechanism",
                     "source": "pathways extracted from the pair's evidence"},
    "mesh":         {"label": "MeSH term",            "group": "Indexing",
                     "source": "Europe PMC MeSH headings"},
    "chemical":     {"label": "Chemical / compound",  "group": "Indexing",
                     "source": "Europe PMC chemical list"},
    "source_type":  {"label": "Evidence type",        "group": "Evidence",
                     "source": "source type of the supporting records"},
    "venue":        {"label": "Journal / registry",   "group": "Evidence",
                     "source": "publication venue of the supporting records"},
    "institution":  {"label": "Institution / sponsor", "group": "Organisation",
                     "source": "trial sponsors and record affiliations"},
    "trial_phase":  {"label": "Clinical phase",       "group": "Clinical",
                     "source": "ClinicalTrials.gov phase field"},
    "trial_status": {"label": "Trial status",         "group": "Clinical",
                     "source": "ClinicalTrials.gov overall status"},
    "condition":    {"label": "Trial condition",      "group": "Clinical",
                     "source": "ClinicalTrials.gov condition list"},
    "intervention": {"label": "Trial intervention",   "group": "Clinical",
                     "source": "ClinicalTrials.gov intervention list"},
}

#: Numeric dimensions the backend can filter on, with the column backing each.
#: Same rule: only columns that exist and are actually populated.
SCALAR_FILTERS: dict[str, dict[str, str]] = {
    "score":                {"column": "score", "label": "Signal score",
                             "group": "Confidence"},
    "enrichment":           {"column": "enrichment", "label": "Enrichment (fold)",
                             "group": "Confidence"},
    "novelty":              {"column": "novelty", "label": "Novelty",
                             "group": "Score components"},
    "biological_relevance": {"column": "biological_relevance",
                             "label": "Biological relevance",
                             "group": "Score components"},
    "evidence_diversity":   {"column": "evidence_diversity",
                             "label": "Evidence diversity",
                             "group": "Score components"},
    "recency_velocity":     {"column": "recency_velocity",
                             "label": "Recency / velocity",
                             "group": "Score components"},
    "clinical_momentum":    {"column": "clinical_momentum",
                             "label": "Clinical momentum",
                             "group": "Score components"},
    "n_evidence":           {"column": "n_evidence",
                             "label": "Supporting documents", "group": "Evidence"},
    "n_source_types":       {"column": "n_source_types",
                             "label": "Distinct source types", "group": "Evidence"},
    "max_phase_rank":       {"column": "max_phase_rank",
                             "label": "Highest trial phase", "group": "Clinical"},
    "max_citations":        {"column": "max_citations",
                             "label": "Peak citation count", "group": "Evidence"},
    "total_enrollment":     {"column": "total_enrollment",
                             "label": "Total trial enrollment", "group": "Clinical"},
}

#: Stratum names, in the order `curate` fills them.
STRATA = ("recent_quality", "best_historical", "mid_period", "top_up")


class Store:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = str(path or SETTINGS.db_path)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        # One connection is shared across the request threads and the API's
        # corpus watcher. sqlite3 serialises individual statements, but the
        # index rebuild is DELETE-then-INSERT: without this lock a read landing
        # between the two would see an empty corpus and the feed would blink to
        # zero cards every time the database changed.
        self._lock = threading.RLock()
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()
        self.refresh_index()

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
        # A new run changes the corpus, so the derived view is stale by
        # definition. Rebuilding here is what makes "database changed ->
        # refetch -> different cards" true rather than aspirational.
        self.refresh_index(force=True)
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

    # --------------------------------------------------------- derived view --

    def _index_signature(self) -> str:
        row = self.conn.execute(
            "SELECT COUNT(*) AS runs, COALESCE(MAX(created_at), '') AS last FROM runs"
        ).fetchone()
        signals = self.conn.execute("SELECT COUNT(*) AS n FROM signals").fetchone()["n"]
        evidence = self.conn.execute("SELECT COUNT(*) AS n FROM evidence").fetchone()["n"]
        return f"{row['runs']}:{row['last']}:{signals}:{evidence}"

    def _meta(self, key: str) -> str | None:
        row = self.conn.execute(
            "SELECT value FROM store_meta WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else None

    def _set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO store_meta (key, value) VALUES (?, ?)",
            (key, value),
        )

    def refresh_index(self, force: bool = False) -> bool:
        """Rebuild the corpus view and the filter directory from stored facts.

        Cheap to call: it no-ops unless runs/signals/evidence actually changed,
        which is what lets the read path call it and still honestly claim to
        reflect the current database state.
        """
        with self._lock:
            signature = self._index_signature()
            if not force and self._meta("index_signature") == signature:
                return False
            return self._rebuild_index(signature)

    def _rebuild_index(self, signature: str) -> bool:
        runs = {
            r["run_id"]: r["created_at"]
            for r in self.conn.execute("SELECT run_id, created_at FROM runs")
        }

        # Evidence, once, keyed by id. The corpus is a few thousand records;
        # loading it beats one query per signal by a wide margin.
        evidence: dict[str, dict[str, Any]] = {}
        for row in self.conn.execute("SELECT evidence_id, payload FROM evidence"):
            try:
                evidence[row["evidence_id"]] = json.loads(row["payload"])
            except json.JSONDecodeError:
                continue

        # For each signal keep the row from the most recently created run that
        # produced it. That is the corpus: "what do we currently believe about
        # this pair", not "what did the last watchlist happen to touch".
        current: dict[str, tuple[str, str, dict[str, Any]]] = {}
        for row in self.conn.execute("SELECT signal_id, run_id, payload FROM signals"):
            created = runs.get(row["run_id"], "")
            keep = current.get(row["signal_id"])
            if keep is not None and keep[1] >= created:
                continue
            try:
                current[row["signal_id"]] = (
                    row["run_id"], created, json.loads(row["payload"])
                )
            except json.JSONDecodeError:
                continue

        rows: list[tuple] = []
        attributes: list[tuple[str, str, str]] = []

        for signal_id, (run_id, created, payload) in current.items():
            attrs: set[tuple[str, str]] = set()
            text: list[str] = []

            drug = payload.get("drug", "")
            disease = payload.get("disease", "")
            if drug:
                attrs.add(("drug", drug))
            if payload.get("drug_id"):
                attrs.add(("drug_id", payload["drug_id"]))
            if disease:
                attrs.add(("disease", disease))
            if payload.get("disease_id"):
                attrs.add(("disease_id", payload["disease_id"]))
            for source in payload.get("source_types") or ():
                attrs.add(("source_type", str(source)))
            text += [drug, disease, payload.get("drug_id", ""),
                     payload.get("disease_id", "")]

            max_phase = 0
            max_cited = 0
            enrollment = 0
            for eid in payload.get("evidence_ids") or ():
                ev = evidence.get(eid)
                if ev is None:
                    continue
                entities = ev.get("entities") or {}
                for kind, key in (("gene", "genes"), ("protein", "proteins"),
                                  ("pathway", "pathways")):
                    for value in entities.get(key) or ():
                        attrs.add((kind, str(value)))
                meta = ev.get("meta") or {}
                for kind, key in (("mesh", "mesh"), ("chemical", "chemicals"),
                                  ("condition", "conditions"),
                                  ("intervention", "interventions"),
                                  ("trial_phase", "phases")):
                    for value in meta.get(key) or ():
                        attrs.add((kind, str(value)))
                if meta.get("overall_status"):
                    attrs.add(("trial_status", str(meta["overall_status"])))
                if ev.get("venue"):
                    attrs.add(("venue", str(ev["venue"])))
                for value in ev.get("institutions") or ():
                    attrs.add(("institution", str(value)))
                max_phase = max(max_phase, _as_int(meta.get("phase_rank")))
                max_cited = max(max_cited, _as_int(meta.get("cited_by")))
                enrollment += _as_int(meta.get("enrollment"))
                # Titles and external ids make search reach the evidence, not
                # just the pair names: "search a rare term" has to be able to
                # find the record that mentions it.
                text.append(str(ev.get("title", "")))
                text.append(str(ev.get("source_id", "")))

            text += [value for _, value in attrs]
            breakdown = payload.get("breakdown") or {}

            def component(name: str) -> float:
                value = breakdown.get(name)
                if value is None:
                    value = payload.get(name)
                return float(value or 0.0)

            rows.append(
                (
                    signal_id, run_id, created,
                    payload.get("drug_id", ""), drug,
                    payload.get("disease_id", ""), disease,
                    float(payload.get("score") or 0.0),
                    payload.get("status", ""),
                    payload.get("first_seen_at", ""),
                    payload.get("last_updated_at", ""),
                    component("novelty"),
                    component("biological_relevance"),
                    component("evidence_diversity"),
                    component("recency_velocity"),
                    component("clinical_momentum"),
                    component("contradiction_penalty"),
                    payload.get("enrichment"),
                    payload.get("enrichment_q"),
                    float(payload.get("evidence_growth") or 0.0),
                    len(payload.get("evidence_ids") or ()),
                    len(payload.get("source_types") or ()),
                    max_phase, max_cited, enrollment,
                    " ".join(t for t in text if t).lower(),
                    json.dumps(payload),
                )
            )
            attributes.extend((signal_id, kind, value) for kind, value in attrs)

        cur = self.conn.cursor()
        cur.execute("DELETE FROM signal_current")
        cur.execute("DELETE FROM signal_attribute")
        cur.executemany(
            "INSERT INTO signal_current (signal_id, run_id, run_created_at,"
            " drug_id, drug, disease_id, disease, score, status, first_seen_at,"
            " last_updated_at, novelty, biological_relevance, evidence_diversity,"
            " recency_velocity, clinical_momentum, contradiction_penalty,"
            " enrichment, enrichment_q, evidence_growth, n_evidence,"
            " n_source_types, max_phase_rank, max_citations, total_enrollment,"
            " search_text, payload)"
            " VALUES (" + ",".join(["?"] * 27) + ")",
            rows,
        )
        cur.executemany(
            "INSERT OR IGNORE INTO signal_attribute (signal_id, kind, value)"
            " VALUES (?, ?, ?)",
            attributes,
        )
        self._set_meta("index_signature", signature)
        self._set_meta("index_built_at", _now())
        self.conn.commit()
        return True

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

    def last_synced_at(self) -> str | None:
        """When the corpus last successfully changed.

        A stored fact - the creation time of the newest run - not a clock
        reading, so a failed refresh cannot make the UI claim a sync.
        """
        row = self.conn.execute("SELECT MAX(created_at) AS last FROM runs").fetchone()
        return row["last"] if row and row["last"] else None

    def corpus_version(self) -> str:
        """Opaque token that changes whenever the stored corpus changes."""
        return self._meta("index_signature") or ""

    # Sort keys the API is allowed to order by. Whitelisted rather than
    # interpolated, because these go straight into SQL.
    SORTS = {
        "score": "score DESC",
        "score_asc": "score ASC",
        "recent": "last_updated_at DESC",
        "oldest": "last_updated_at ASC",
        "first_seen": "first_seen_at DESC",
        "evidence": "n_evidence DESC",
        "enrichment": "enrichment DESC",
    }

    def _signal_query(
        self,
        status: str | None,
        query: str | None,
        source_types: Sequence[str] | None,
        min_score: float | None,
        max_score: float | None,
        min_enrichment: float | None,
        since: str | None,
        until: str | None,
        run_id: str | None = None,
        attributes: Sequence[tuple[str, str]] | None = None,
        scalars: Sequence[tuple[str, float]] | None = None,
    ) -> tuple[str, list[Any]]:
        """Build the shared WHERE clause for both the page and its total.

        One builder means the count and the rows can never disagree - a
        mismatch there is what produces phantom pages.
        """
        sql = " FROM signal_current WHERE 1 = 1"
        params: list[Any] = []

        if run_id:
            sql += " AND run_id = ?"
            params.append(run_id)

        if status:
            sql += " AND status = ?"
            params.append(status)

        if query:
            # search_text carries the pair, its identifiers, every extracted
            # attribute and the titles of the supporting records, so a search
            # can find a signal by a gene or a MeSH term, not only by name.
            for token in query.strip().lower().split():
                sql += " AND search_text LIKE ?"
                params.append(f"%{token}%")

        for source in source_types or ():
            # A signal matches only if it carries every requested source type.
            sql += (
                " AND EXISTS (SELECT 1 FROM signal_attribute a"
                " WHERE a.signal_id = signal_current.signal_id"
                " AND a.kind = 'source_type' AND a.value = ?)"
            )
            params.append(source)

        for kind, value in attributes or ():
            if kind not in ATTRIBUTE_KINDS:
                continue
            sql += (
                " AND EXISTS (SELECT 1 FROM signal_attribute a"
                " WHERE a.signal_id = signal_current.signal_id"
                " AND a.kind = ? AND a.value = ?)"
            )
            params += [kind, value]

        for name, floor in scalars or ():
            spec = SCALAR_FILTERS.get(name)
            if spec is None:
                continue
            column = spec["column"]
            # NULL means "never measured". Excluded when a floor is requested
            # rather than silently treated as zero.
            sql += f" AND {column} IS NOT NULL AND {column} >= ?"
            params.append(floor)

        if min_score is not None:
            sql += " AND score >= ?"
            params.append(min_score)
        if max_score is not None:
            sql += " AND score <= ?"
            params.append(max_score)

        if min_enrichment is not None:
            sql += " AND enrichment IS NOT NULL AND enrichment >= ?"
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

    # -- curated default set -------------------------------------------------

    #: Shape of the curated working set. Deterministic and inspectable: the
    #: same corpus and the same filters always produce the same selection, and
    #: the API reports how many records each stratum contributed.
    CURATION = {
        "target": 650,
        "recent": 200,
        "recent_score_floor": 45.0,
        "historical": 250,
        "middle": 200,
    }

    def curate(
        self,
        where: str,
        params: list[Any],
        target: int | None = None,
    ) -> tuple[dict[str, str], dict[str, Any]]:
        """Select a working set: recent quality + best historical + middle period.

        Returns {signal_id: stratum} and the accounting behind it. The
        accounting is not decoration - a selection nobody can explain is
        indistinguishable from "the first N rows", which is the thing it
        replaces.
        """
        conf = dict(self.CURATION)
        if target:
            scale = target / float(self.CURATION["target"])
            conf["target"] = target
            for key in ("recent", "historical", "middle"):
                conf[key] = max(1, int(round(self.CURATION[key] * scale)))

        candidates = self._fetchall(
            f"SELECT signal_id, score, last_updated_at{where}"
            " ORDER BY last_updated_at DESC, signal_id ASC",
            params,
        )

        pool = [
            (r["signal_id"], float(r["score"] or 0.0), r["last_updated_at"] or "")
            for r in candidates
        ]
        chosen: dict[str, str] = {}

        # A. recent, but only above a real quality floor. Recency alone is how
        #    a feed fills with noise that happens to be new.
        floor = float(conf["recent_score_floor"])
        recent = 0
        for sid, score, _ in pool:
            if recent >= conf["recent"]:
                break
            if score >= floor:
                chosen[sid] = "recent_quality"
                recent += 1

        # B. the strongest signals in the corpus, regardless of age.
        by_score = sorted(pool, key=lambda r: (-r[1], r[0]))
        historical = 0
        for sid, _, _ in by_score:
            if historical >= conf["historical"]:
                break
            if sid not in chosen:
                chosen[sid] = "best_historical"
                historical += 1

        # C. the middle of the timeline, so the set is not two clusters at the
        #    ends of the corpus with a hole between them.
        dated = [r for r in pool if r[2]]
        middle = 0
        if dated:
            ordered = sorted(dated, key=lambda r: r[2])
            lo = ordered[len(ordered) // 4][2]
            hi = ordered[(3 * len(ordered)) // 4][2]
            for sid, _, updated in by_score:
                if middle >= conf["middle"]:
                    break
                if sid in chosen or not (lo <= updated <= hi):
                    continue
                chosen[sid] = "mid_period"
                middle += 1

        # D. top up to the target with whatever scores highest and is left, so
        #    a narrow filter still returns everything it matched.
        for sid, _, _ in by_score:
            if len(chosen) >= conf["target"]:
                break
            if sid not in chosen:
                chosen[sid] = "top_up"

        strata: dict[str, int] = {name: 0 for name in STRATA}
        for stratum in chosen.values():
            strata[stratum] += 1

        return chosen, {
            "mode": "curated",
            "matched": len(pool),
            "selected": len(chosen),
            "target": conf["target"],
            "recent_score_floor": floor,
            "strata": strata,
            "explanation": {
                "recent_quality": f"most recent signals scoring >= {floor:g}",
                "best_historical": "highest scoring signals of any age",
                "mid_period": (
                    "highest scoring signals from the middle half of the "
                    "corpus timeline"
                ),
                "top_up": "highest scoring remainder, to reach the target size",
            },
        }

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
        attributes: Sequence[tuple[str, str]] | None = None,
        scalars: Sequence[tuple[str, float]] | None = None,
        select: str = "all",
        target: int | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """One page of signals plus the total matching the same filters."""
        rows, total, _ = self.signal_page(
            status=status, limit=limit, offset=offset, run_id=run_id, query=query,
            source_types=source_types, min_score=min_score, max_score=max_score,
            min_enrichment=min_enrichment, since=since, until=until, sort=sort,
            attributes=attributes, scalars=scalars, select=select, target=target,
        )
        return rows, total

    def _fetchall(self, sql: str, params: Sequence[Any]) -> list[sqlite3.Row]:
        """Read under the same lock the index rebuild takes."""
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    def signal_page(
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
        attributes: Sequence[tuple[str, str]] | None = None,
        scalars: Sequence[tuple[str, float]] | None = None,
        select: str = "all",
        target: int | None = None,
    ) -> tuple[list[dict[str, Any]], int, dict[str, Any] | None]:
        """Page, total, and - in curated mode - the selection accounting.

        `total` is the size of the *working set*, so paging never walks off the
        end of a curated selection, and the pager reports the number of records
        the feed actually holds.
        """
        where, params = self._signal_query(
            status, query, source_types, min_score, max_score, min_enrichment,
            since, until, run_id=run_id, attributes=attributes, scalars=scalars,
        )

        curation: dict[str, Any] | None = None
        strata: dict[str, str] = {}

        if select == "curated":
            strata, curation = self.curate(where, params, target=target)
            if not strata:
                return [], 0, curation
            ids = list(strata)
            where = f"{where} AND signal_id IN ({','.join(['?'] * len(ids))})"
            params = [*params, *ids]

        total = self._fetchall(f"SELECT COUNT(*){where}", params)[0][0]

        order = self.SORTS.get(sort, self.SORTS["score"])
        rows = self._fetchall(
            f"SELECT signal_id, payload{where} ORDER BY {order}, signal_id ASC"
            " LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )
        out = []
        for row in rows:
            payload = json.loads(row["payload"])
            if curation is not None:
                # Which stratum put this card in the feed - so the mix is
                # visible in the UI rather than asserted in a comment.
                payload["stratum"] = strata.get(row["signal_id"], "")
            out.append(payload)
        return out, total, curation

    def signal_facets(self, run_id: str | None = None) -> dict[str, Any]:
        """The filter directory, derived from the data actually stored.

        The filter modal is built from this, so it can never offer a filter the
        backend cannot honour, and every count beside an option is real.
        """
        self.refresh_index()

        scope = " WHERE run_id = ?" if run_id else ""
        args: tuple = (run_id,) if run_id else ()

        # One lock for the whole directory: the counts beside the options and
        # the totals in the header have to describe the same corpus.
        with self._lock:
            return self._build_facets(scope, args)

    def _build_facets(self, scope: str, args: tuple) -> dict[str, Any]:
        statuses = [
            r["status"]
            for r in self.conn.execute(
                f"SELECT DISTINCT status FROM signal_current{scope}"
                " ORDER BY status ASC", args,
            )
        ]
        sources = [
            r["value"]
            for r in self.conn.execute(
                "SELECT DISTINCT value FROM signal_attribute"
                " WHERE kind = 'source_type' ORDER BY value ASC"
            )
        ]

        # Values only, alphabetically, with no counts and no cap.
        #
        # No counts: a count is only meaningful against one particular query,
        # and this directory is global. Showing "481" beside a gene invites the
        # reader to treat it as the size of the result they are about to get,
        # which it is not once any other filter is combined with it. The honest
        # answer comes from the request the click makes.
        #
        # No cap: every value the corpus contains is offered, so combining
        # filters can legitimately land on a value that matches nothing right
        # now. An option that returns zero is a real answer about the corpus.
        categories = []
        for kind, spec in ATTRIBUTE_KINDS.items():
            values = [
                r["value"]
                for r in self.conn.execute(
                    "SELECT DISTINCT value FROM signal_attribute"
                    " WHERE kind = ? ORDER BY value ASC",
                    (kind,),
                )
            ]
            if not values:
                continue          # no data -> no filter. Never a fabricated one.
            categories.append(
                {
                    "id": kind,
                    "label": spec["label"],
                    "group": spec["group"],
                    "source": spec["source"],
                    "options": values,
                }
            )

        scalars = []
        for name, spec in SCALAR_FILTERS.items():
            row = self.conn.execute(
                f"SELECT MIN({spec['column']}) AS lo, MAX({spec['column']}) AS hi,"
                f" COUNT({spec['column']}) AS n FROM signal_current{scope}", args,
            ).fetchone()
            if not row or not row["n"] or row["hi"] is None:
                continue
            if row["lo"] == row["hi"]:
                continue          # a range with one value filters nothing
            scalars.append(
                {
                    "id": name,
                    "label": spec["label"],
                    "group": spec["group"],
                    "min": row["lo"],
                    "max": row["hi"],
                    "measured": row["n"],
                }
            )

        bounds = self.conn.execute(
            f"SELECT MIN(score), MAX(score), MIN(last_updated_at),"
            f" MAX(last_updated_at), COUNT(*) FROM signal_current{scope}", args,
        ).fetchone()
        latest = self.latest_run()

        return {
            "run_id": latest["run_id"] if latest else "",
            "statuses": statuses,
            "source_types": sources,
            "score_min": bounds[0] if bounds and bounds[0] is not None else 0,
            "score_max": bounds[1] if bounds and bounds[1] is not None else 100,
            "updated_min": bounds[2] if bounds else None,
            "updated_max": bounds[3] if bounds else None,
            "total": bounds[4] if bounds else 0,
            "categories": categories,
            "scalars": scalars,
            "last_synced_at": self.last_synced_at(),
            "corpus_version": self.corpus_version(),
        }

    def signal(self, signal_id: str) -> dict[str, Any] | None:
        rows = self._fetchall(
            "SELECT payload FROM signal_current WHERE signal_id = ?", (signal_id,)
        )
        row = rows[0] if rows else None
        if row is None:
            row = self.conn.execute(
                "SELECT payload FROM signals WHERE signal_id = ?"
                " ORDER BY last_updated_at DESC LIMIT 1",
                (signal_id,),
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def signal_evidence(self, signal_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT e.payload FROM evidence e"
            " JOIN (SELECT DISTINCT evidence_id FROM signal_evidence"
            "       WHERE signal_id = ?) se ON se.evidence_id = e.evidence_id"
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
        for table in ("runs", "evidence", "signals", "feedback", "signal_current"):
            out[table] = self.conn.execute(
                f"SELECT COUNT(*) AS n FROM {table}"
            ).fetchone()["n"]
        return out

    def close(self) -> None:
        self.conn.close()

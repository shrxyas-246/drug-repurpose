"""Drug-disease indication reference, with provenance.

This replaces the 102-row hand-compiled seed table that the first backtest
showed to be the binding constraint on precision: established indications the
seed table did not cover (naproxen -> osteoarthritis, atorvastatin ->
myocardial infarction, vardenafil -> erectile dysfunction) stayed in the novel
pool and outranked the genuinely novel target.

Design points that matter:

* **Canonical ids only.** Rows are keyed on the same identifiers the live
  pipeline produces - RxNorm for drugs, MONDO for diseases - so the lookup is
  an exact match on ids rather than a string comparison. A row that cannot be
  normalised is not stored; it is reported as unmapped by the importer.
* **Provenance on every row.** Source, the source's own identifiers, the
  relationship type, the source version and the import timestamp. Nothing in
  this table is anonymous, and every suppression can be traced to a record.
* **Source-scoped replacement.** Re-importing a source replaces exactly that
  source's rows in one transaction, so imports are idempotent and two sources
  never clobber each other.
* **Two backends, one schema.** PostgreSQL when a DSN is configured, SQLite
  otherwise. The DDL and the index are the same statements either way; only the
  parameter placeholder differs.
"""
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

from ..config import SETTINGS

# Reference rows carry an indication-level date only when the source actually
# supplies one. See noise/known.py for why an undated row cannot be used to
# suppress inside a backtest.
DDL = [
    """
    CREATE TABLE IF NOT EXISTS indication_reference (
        drug_id             TEXT    NOT NULL,
        disease_id          TEXT    NOT NULL,
        source              TEXT    NOT NULL,
        source_drug_id      TEXT,
        source_disease_id   TEXT,
        source_drug_name    TEXT,
        source_disease_name TEXT,
        relationship_type   TEXT    NOT NULL,
        max_phase           REAL,
        known_since         INTEGER,
        drug_first_approval INTEGER,
        source_version      TEXT    NOT NULL,
        imported_at         TEXT    NOT NULL,
        PRIMARY KEY (drug_id, disease_id, source, relationship_type)
    )
    """,
    # The lookup the filter performs for every candidate pair.
    """
    CREATE INDEX IF NOT EXISTS idx_indication_lookup
        ON indication_reference (drug_id, disease_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_indication_drug
        ON indication_reference (drug_id)
    """,
    """
    CREATE TABLE IF NOT EXISTS indication_reference_import (
        source          TEXT NOT NULL,
        source_version  TEXT NOT NULL,
        imported_at     TEXT NOT NULL,
        rows_imported   INTEGER NOT NULL,
        rows_unmapped   INTEGER NOT NULL,
        detail          TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (source, source_version, imported_at)
    )
    """,
]


@dataclass(frozen=True)
class IndicationRecord:
    """One reference assertion that a drug treats a disease."""

    drug_id: str                       # RXCUI:...
    disease_id: str                    # MONDO:...
    source: str                        # chembl | curated | ...
    relationship_type: str             # approved_indication | investigational | ...
    source_drug_id: str = ""
    source_disease_id: str = ""
    source_drug_name: str = ""
    source_disease_name: str = ""
    max_phase: float | None = None
    known_since: int | None = None     # indication-level year, when the source has one
    drug_first_approval: int | None = None
    source_version: str = ""
    imported_at: str = ""

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def is_dated(self) -> bool:
        return self.known_since is not None


_COLUMNS = (
    "drug_id", "disease_id", "source", "source_drug_id", "source_disease_id",
    "source_drug_name", "source_disease_name", "relationship_type", "max_phase",
    "known_since", "drug_first_approval", "source_version", "imported_at",
)


class IndicationReferenceStore:
    """Indexed (drug_id, disease_id) lookup over the imported reference sources."""

    def __init__(
        self,
        dsn: str | None = None,
        sqlite_path: str | None = None,
    ) -> None:
        self.dsn = dsn if dsn is not None else os.environ.get("BIOARB_PG_DSN", "")
        self.backend = "postgresql" if self.dsn else "sqlite"
        self.sqlite_path = str(sqlite_path or SETTINGS.db_path)

        if self.backend == "postgresql":
            import psycopg2  # imported lazily so SQLite users need no driver

            self.conn = psycopg2.connect(self.dsn)
            self.conn.autocommit = False
            self._ph = "%s"
        else:
            self.conn = sqlite3.connect(self.sqlite_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self._ph = "?"

        self.ensure_schema()

    # -- schema -------------------------------------------------------------

    def ensure_schema(self) -> None:
        """Idempotent migration. Both backends accept these statements as-is."""
        cur = self.conn.cursor()
        for statement in DDL:
            cur.execute(statement)
        self.conn.commit()

    def _sql(self, template: str) -> str:
        return template.replace("?", self._ph)

    # -- import -------------------------------------------------------------

    def replace_source(
        self,
        source: str,
        records: Sequence[IndicationRecord],
        source_version: str,
        rows_unmapped: int = 0,
        detail: str = "",
    ) -> int:
        """Atomically swap in a source's rows. Re-running an import is safe."""
        stamp = datetime.now(timezone.utc).isoformat()
        cur = self.conn.cursor()
        try:
            cur.execute(self._sql("DELETE FROM indication_reference WHERE source = ?"),
                        (source,))
            placeholders = ", ".join(["?"] * len(_COLUMNS))
            insert = self._sql(
                f"INSERT INTO indication_reference ({', '.join(_COLUMNS)}) "
                f"VALUES ({placeholders})"
            )
            seen: set[tuple[str, str, str, str]] = set()
            rows = []
            duplicates = 0
            for rec in records:
                key = (rec.drug_id, rec.disease_id, rec.source, rec.relationship_type)
                if key in seen:
                    # The primary key would reject these; counting them keeps the
                    # import report honest about what the source actually contained.
                    duplicates += 1
                    continue
                seen.add(key)
                rows.append(
                    (
                        rec.drug_id, rec.disease_id, rec.source, rec.source_drug_id,
                        rec.source_disease_id, rec.source_drug_name,
                        rec.source_disease_name, rec.relationship_type, rec.max_phase,
                        rec.known_since, rec.drug_first_approval,
                        source_version or rec.source_version, stamp,
                    )
                )
            cur.executemany(insert, rows)
            cur.execute(
                self._sql(
                    "INSERT INTO indication_reference_import"
                    " (source, source_version, imported_at, rows_imported,"
                    "  rows_unmapped, detail) VALUES (?, ?, ?, ?, ?, ?)"
                ),
                (source, source_version, stamp, len(rows), rows_unmapped,
                 detail + (f"; {duplicates} duplicate rows collapsed" if duplicates else "")),
            )
            self.conn.commit()
            return len(rows)
        except Exception:
            self.conn.rollback()
            raise

    # -- lookup -------------------------------------------------------------

    def lookup(self, drug_id: str, disease_id: str) -> list[IndicationRecord]:
        """Every reference assertion for one canonical pair. Uses the index."""
        cur = self.conn.cursor()
        cur.execute(
            self._sql(
                f"SELECT {', '.join(_COLUMNS)} FROM indication_reference"
                " WHERE drug_id = ? AND disease_id = ?"
            ),
            (drug_id, disease_id),
        )
        return [self._row_to_record(r) for r in cur.fetchall()]

    def load_all(self) -> dict[tuple[str, str], list[IndicationRecord]]:
        """Whole table as an in-memory index.

        A run checks thousands of pairs against a reference of tens of thousands
        of rows; one scan beats thousands of round trips, and the result is a
        deterministic snapshot for the duration of the run.
        """
        cur = self.conn.cursor()
        cur.execute(f"SELECT {', '.join(_COLUMNS)} FROM indication_reference")
        index: dict[tuple[str, str], list[IndicationRecord]] = {}
        for row in cur.fetchall():
            rec = self._row_to_record(row)
            index.setdefault((rec.drug_id, rec.disease_id), []).append(rec)
        return index

    def _row_to_record(self, row: Any) -> IndicationRecord:
        values = dict(zip(_COLUMNS, tuple(row)))
        return IndicationRecord(
            drug_id=values["drug_id"],
            disease_id=values["disease_id"],
            source=values["source"],
            relationship_type=values["relationship_type"],
            source_drug_id=values["source_drug_id"] or "",
            source_disease_id=values["source_disease_id"] or "",
            source_drug_name=values["source_drug_name"] or "",
            source_disease_name=values["source_disease_name"] or "",
            max_phase=values["max_phase"],
            known_since=values["known_since"],
            drug_first_approval=values["drug_first_approval"],
            source_version=values["source_version"] or "",
            imported_at=values["imported_at"] or "",
        )

    # -- reporting ----------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        cur = self.conn.cursor()
        cur.execute("SELECT COUNT(*) FROM indication_reference")
        total = cur.fetchone()[0]
        cur.execute(
            "SELECT source, COUNT(*), SUM(CASE WHEN known_since IS NULL THEN 0 ELSE 1 END)"
            " FROM indication_reference GROUP BY source"
        )
        per_source = {
            r[0]: {"rows": r[1], "dated": r[2] or 0} for r in cur.fetchall()
        }
        cur.execute("SELECT COUNT(DISTINCT drug_id), COUNT(DISTINCT disease_id)"
                    " FROM indication_reference")
        drugs, diseases = cur.fetchone()
        return {
            "backend": self.backend,
            "location": self.dsn or self.sqlite_path,
            "total_rows": total,
            "distinct_drugs": drugs,
            "distinct_diseases": diseases,
            "per_source": per_source,
        }

    def imports(self) -> list[dict[str, Any]]:
        cur = self.conn.cursor()
        cur.execute(
            "SELECT source, source_version, imported_at, rows_imported, rows_unmapped,"
            " detail FROM indication_reference_import ORDER BY imported_at DESC"
        )
        keys = ("source", "source_version", "imported_at", "rows_imported",
                "rows_unmapped", "detail")
        return [dict(zip(keys, tuple(r))) for r in cur.fetchall()]

    def close(self) -> None:
        self.conn.close()

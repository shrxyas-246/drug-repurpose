"""Import a real drug-disease indication reference into the reference store.

WHY THIS SOURCE
---------------
Primary source: the **Open Targets Platform `clinical_indication` dataset**
(EMBL-EBI, CC0), which redistributes ChEMBL's curated drug-indication
assertions as versioned bulk Parquet files. 86,468 assertions covering 11,364
distinct drugs, against the 102 rows the hand-compiled seed table carried.

It was chosen over the alternatives for four reasons:

  * **Canonical identifiers out of the box.** 81% of its disease identifiers are
    already MONDO ids - the exact identifier space this pipeline normalises to.
    The remainder (EFO, HP, Orphanet) map through MONDO's own cross-references,
    so diseases are matched by identifier, never by fuzzy name comparison.
  * **Strength of assertion.** `maxClinicalStage` separates an approved
    indication from a phase-1 investigation, so the filter can suppress
    established indications without suppressing every speculative trial.
  * **Stable, versioned bulk download.** ChEMBL's own REST API was returning
    HTTP 500 across every endpoint while this was being built; a 5 MB versioned
    file from the EBI FTP is a sturdier dependency than a live API for a
    reference that changes quarterly.
  * **Licensing.** CC0, freely redistributable.

RTX-KG2 was considered and rejected for the MVP: it is a multi-gigabyte
knowledge-graph dump whose drug-disease edges are themselves aggregated from
sources including ChEMBL, and ingesting it would mean standing up graph
infrastructure the brief explicitly defers. The store's `source` column exists
precisely so RTX-KG2, DrugCentral or repoDB can be added later as additional
sources without touching the filter or the scoring pipeline.

NORMALISATION PATH (the pipeline's own, not a parallel one)
-----------------------------------------------------------
    OT drugId (CHEMBL*) -> molecule name / synonyms / trade names
                        -> project Lexicon (RxNorm) -> RXCUI:*
    OT diseaseId        -> MONDO id directly, or MONDO xref index -> MONDO:*

Anything that fails to normalise is counted and reported, never guessed at.

DATES
-----
Neither Open Targets nor ChEMBL dates an indication. Rows are imported with
`known_since = NULL`. What an undated row is permitted to do is decided by the
filter, not here - see bio_arb/noise/known.py, which refuses to let an undated
row suppress inside a backtest because that would be anachronistic.

Run:
    python scripts/build_indication_reference.py
    python scripts/build_indication_reference.py --skip-open-targets  # curated only
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bio_arb.config import CACHE, REFERENCE  # noqa: E402
from bio_arb.models import EntityKind  # noqa: E402
from bio_arb.normalize.lexicon import Lexicon  # noqa: E402
from bio_arb.storage.reference_db import (  # noqa: E402
    IndicationRecord,
    IndicationReferenceStore,
)

OT_BASE = "https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/latest/output/"
UA = {"User-Agent": "biotech-arbitrage-engine/0.1 (research prototype)"}

# Open Targets clinical stage -> our relationship vocabulary.
STAGE_TO_RELATIONSHIP = {
    "APPROVAL": "approved_indication",
    "PREAPPROVAL": "approved_indication",
    "PHASE_3": "investigational_indication",
    "PHASE_2_3": "investigational_indication",
    "PHASE_2": "investigational_indication",
    "PHASE_1_2": "early_investigational_indication",
    "PHASE_1": "early_investigational_indication",
    "EARLY_PHASE_1": "early_investigational_indication",
    "IND": "early_investigational_indication",
    "PRECLINICAL": "reported_indication",
    "UNKNOWN": "reported_indication",
}

STAGE_TO_PHASE = {
    "APPROVAL": 4.0, "PREAPPROVAL": 3.5, "PHASE_3": 3.0, "PHASE_2_3": 2.5,
    "PHASE_2": 2.0, "PHASE_1_2": 1.5, "PHASE_1": 1.0, "EARLY_PHASE_1": 0.5,
    "IND": 0.5, "PRECLINICAL": 0.0, "UNKNOWN": None,
}


# ---------------------------------------------------------------------------
# download helpers
# ---------------------------------------------------------------------------

def _cache_dir() -> Path:
    d = CACHE / "reference"
    d.mkdir(parents=True, exist_ok=True)
    return d


def download(url: str, name: str, force: bool = False) -> Path:
    target = _cache_dir() / name
    if target.exists() and not force:
        print(f"    using cached {name} ({target.stat().st_size / 1e6:.1f} MB)")
        return target
    print(f"    downloading {name} ...")
    with httpx.Client(headers=UA, follow_redirects=True, timeout=600) as client:
        resp = client.get(url)
        resp.raise_for_status()
        target.write_bytes(resp.content)
    print(f"    saved {name} ({target.stat().st_size / 1e6:.1f} MB)")
    return target


def find_parquet(subdir: str) -> str:
    with httpx.Client(headers=UA, follow_redirects=True, timeout=120) as client:
        text = client.get(OT_BASE + subdir).text
    files = [h for h in re.findall(r'href="([^"?][^"]*)"', text) if h.endswith(".parquet")]
    if not files:
        raise RuntimeError(f"no parquet file found in {subdir}")
    return files[0]


def open_targets_version() -> str:
    """Resolve what `latest` currently points at, for provenance."""
    try:
        with httpx.Client(headers=UA, follow_redirects=True, timeout=120) as client:
            text = client.get(
                "https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/"
            ).text
        versions = sorted(
            set(re.findall(r'href="(\d{2}\.\d{2})/"', text))
        )
        if versions:
            return f"OpenTargets_{versions[-1]}"
    except Exception:
        pass
    return f"OpenTargets_latest@{datetime.now(timezone.utc).date().isoformat()}"


# ---------------------------------------------------------------------------
# identifier mapping
# ---------------------------------------------------------------------------

def build_xref_index(path: Path | None = None) -> dict[str, str]:
    """Map every MONDO cross-reference, and every MONDO id, onto a MONDO id."""
    path = path or REFERENCE / "diseases.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    index: dict[str, str] = {}
    for entry in payload["entries"]:
        mondo_id = entry["id"]
        index.setdefault(mondo_id.upper(), mondo_id)
        for xref in entry.get("xrefs", []) or []:
            index.setdefault(xref.strip().upper(), mondo_id)
    return index


def map_disease(xrefs: dict[str, str], disease_id: str | None) -> tuple[str | None, str]:
    """Open Targets ontology id -> MONDO id.

    Open Targets writes identifiers with an underscore (MONDO_0005148); MONDO's
    own files use a colon. Normalising the separator is the whole trick for the
    81% that are already MONDO.
    """
    if not disease_id:
        return None, ""
    key = disease_id.strip().upper().replace("_", ":", 1)
    hit = xrefs.get(key)
    return (hit, key) if hit else (None, key)


def map_drug(lexicon: Lexicon, molecule: dict | None) -> tuple[str | None, str]:
    """ChEMBL molecule -> RXCUI, through the pipeline's own lexicon.

    Preferred name first, then synonyms, then trade names, which is what makes
    brand-name-only reference rows resolvable at all.
    """
    if not molecule:
        return None, ""
    names: list[str] = []
    if molecule.get("name"):
        names.append(str(molecule["name"]).strip())
    for field in ("synonyms", "tradeNames"):
        for item in molecule.get(field) or []:
            if isinstance(item, dict):
                value = item.get("label") or item.get("name") or ""
            else:
                value = str(item)
            value = value.strip()
            if value:
                names.append(value)
    for name in names:
        hit = lexicon.resolve(name, EntityKind.DRUG, case_insensitive=True)
        if hit is not None:
            return hit.id, name
    return None, ""


# ---------------------------------------------------------------------------
# curated overlay
# ---------------------------------------------------------------------------

def import_curated(store: IndicationReferenceStore, lexicon: Lexicon) -> tuple[int, int]:
    """The hand-compiled table stays, as the only source with real dates.

    It is no longer the whole reference; it is the dated overlay on top of it,
    and it is the only source a backtest is allowed to use for suppression.
    """
    import csv

    path = REFERENCE / "known_indications.tsv"
    if not path.exists():
        return 0, 0
    records: list[IndicationRecord] = []
    unmapped = 0
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(
            (line for line in fh if not line.startswith("#")), delimiter="\t"
        ):
            drug = (row.get("drug") or "").strip()
            disease = (row.get("disease") or "").strip()
            if not drug or not disease:
                continue
            d = lexicon.resolve(drug, EntityKind.DRUG, case_insensitive=True)
            s = lexicon.resolve(disease, EntityKind.DISEASE, case_insensitive=True)
            if not d or not s:
                unmapped += 1
                continue
            try:
                year = int((row.get("known_since") or "0").strip())
            except ValueError:
                year = 0
            records.append(
                IndicationRecord(
                    drug_id=d.id,
                    disease_id=s.id,
                    source="curated",
                    relationship_type="curated_approval",
                    source_drug_name=drug,
                    source_disease_name=disease,
                    known_since=year or None,
                    max_phase=4.0,
                )
            )
    written = store.replace_source(
        "curated", records,
        source_version=f"seed-{datetime.now(timezone.utc).date().isoformat()}",
        rows_unmapped=unmapped,
        detail="hand-compiled approval years; the only dated source",
    )
    return written, unmapped


# ---------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=None, help="PostgreSQL DSN (else BIOARB_PG_DSN/SQLite)")
    ap.add_argument("--skip-open-targets", action="store_true")
    ap.add_argument("--force-download", action="store_true")
    args = ap.parse_args()

    import pyarrow.parquet as pq

    print("loading project lexicon ...")
    lexicon = Lexicon.load()
    print(f"  {lexicon.stats}")

    store = IndicationReferenceStore(dsn=args.dsn)
    print(f"reference store: {store.backend} at {store.dsn or store.sqlite_path}")

    print("\nimporting curated overlay ...")
    curated_rows, curated_unmapped = import_curated(store, lexicon)
    print(f"  curated: {curated_rows} rows ({curated_unmapped} unmapped)")

    if args.skip_open_targets:
        print(json.dumps(store.stats(), indent=2))
        store.close()
        return

    version = open_targets_version()
    print(f"\nOpen Targets release: {version}")

    print("  fetching datasets ...")
    ind_file = download(
        OT_BASE + "clinical_indication/" + find_parquet("clinical_indication/"),
        "ot_clinical_indication.parquet", args.force_download,
    )
    mol_file = download(
        OT_BASE + "drug_molecule/" + find_parquet("drug_molecule/"),
        "ot_drug_molecule.parquet", args.force_download,
    )

    print("\nbuilding MONDO xref index ...")
    xrefs = build_xref_index()
    print(f"  {len(xrefs)} identifiers indexed")

    print("\nreading molecules ...")
    mol_table = pq.read_table(
        mol_file, columns=["id", "name", "synonyms", "tradeNames"]
    )
    molecules = {row["id"]: row for row in mol_table.to_pylist()}
    print(f"  {len(molecules)} molecules")

    print("reading indications ...")
    ind_table = pq.read_table(
        ind_file, columns=["drugId", "diseaseId", "maxClinicalStage"]
    )
    rows = ind_table.to_pylist()
    print(f"  {len(rows)} indication assertions")

    # Resolve each distinct drug once; thousands of assertions share a molecule.
    print("\nnormalising drugs ...")
    drug_cache: dict[str, tuple[str | None, str]] = {}
    for chembl_id in {r["drugId"] for r in rows if r.get("drugId")}:
        drug_cache[chembl_id] = map_drug(lexicon, molecules.get(chembl_id))
    resolved_drugs = sum(1 for v in drug_cache.values() if v[0])
    print(f"  {resolved_drugs} / {len(drug_cache)} distinct drugs mapped to RxNorm")

    print("normalising diseases and assembling records ...")
    records: list[IndicationRecord] = []
    reasons: Counter = Counter()
    lexicon_reachable = 0
    for row in rows:
        drug_id, matched_name = drug_cache.get(row.get("drugId", ""), (None, ""))
        disease_id, key = map_disease(xrefs, row.get("diseaseId"))
        if drug_id is None and disease_id is None:
            reasons["neither drug nor disease mapped"] += 1
            continue
        if drug_id is None:
            reasons["drug not in RxNorm lexicon"] += 1
            continue
        if disease_id is None:
            reasons["disease id has no MONDO equivalent"] += 1
            continue

        stage = row.get("maxClinicalStage") or "UNKNOWN"
        records.append(
            IndicationRecord(
                drug_id=drug_id,
                disease_id=disease_id,
                source="open_targets",
                relationship_type=STAGE_TO_RELATIONSHIP.get(stage, "reported_indication"),
                source_drug_id=row.get("drugId", ""),
                source_disease_id=key,
                source_drug_name=matched_name,
                source_disease_name="",
                max_phase=STAGE_TO_PHASE.get(stage),
                known_since=None,        # the source does not date indications
                source_version=version,
            )
        )
        reasons["mapped"] += 1
        if disease_id in lexicon.by_id:
            lexicon_reachable += 1

    unmapped = sum(v for k, v in reasons.items() if k != "mapped")
    written = store.replace_source(
        "open_targets", records, source_version=version, rows_unmapped=unmapped,
        detail=(
            "Open Targets clinical_indication (ChEMBL-derived); disease via MONDO "
            "id/xref, drug via the pipeline RxNorm lexicon"
        ),
    )

    print(f"\n  imported {written} rows, {unmapped} unmapped")
    for reason, count in reasons.most_common():
        print(f"    {reason:42s} {count}")
    print(
        f"\n  normalisation coverage : {reasons['mapped'] / max(len(rows), 1) * 100:.1f}%"
        f" of assertions"
    )
    print(
        f"  reachable by pipeline  : {lexicon_reachable} rows whose disease survives"
        f" the lexicon's own filters"
    )
    print("\nstore stats:")
    print(json.dumps(store.stats(), indent=2))
    store.close()


if __name__ == "__main__":
    main()

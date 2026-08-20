"""Build the reference vocabularies used for entity normalisation.

Sources (all public / redistribution-friendly):
  * drugs    - RxNorm via the public RxNav REST API (RxNorm is US public domain).
               Ingredients (tty=IN) are the canonical drug concepts; brand names
               (tty=BN) become synonyms of their ingredient, resolved through
               RxNav so that "Viagra" and "sildenafil" collapse to one id.
  * diseases - MONDO disease ontology (CC-BY 4.0): labels, exact synonyms,
               immediate is_a parents (used for evidence roll-up) and xrefs
               (used to map external indication references onto MONDO).
  * genes    - HGNC complete set (free), approved symbols + aliases + previous
               symbols.

Case is preserved verbatim: the matcher needs it to tell the acronym ALS
(amyotrophic lateral sclerosis) from the ordinary word als, and lowercasing
here would throw that signal away irrecoverably.

Output: data/reference/{drugs,diseases,genes}.json

Run:  python scripts/build_reference.py [--skip-brands]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bio_arb.config import REFERENCE  # noqa: E402

RXNAV = "https://rxnav.nlm.nih.gov/REST"
MONDO_URL = "https://purl.obolibrary.org/obo/mondo.obo"
HGNC_URL = (
    "https://storage.googleapis.com/public-download-files/hgnc/tsv/tsv/hgnc_complete_set.txt"
)

# Ingredient names that are chemical formulae or lab reagents rather than
# recognisable drug mentions in prose. Dropping them keeps the matcher fast and
# stops nonsense candidates.
_JUNK = re.compile(r"[0-9]{2,}|[(),\[\]{}]|(^| )\d|-\d|\bacid\b.*\bester\b")


def _get(client: httpx.Client, url: str, params: dict | None = None, tries: int = 3):
    for i in range(tries):
        try:
            r = client.get(url, params=params, timeout=120)
            r.raise_for_status()
            return r.json()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(1.5 * (i + 1))
    return None


def looks_like_junk(name: str) -> bool:
    if len(name) < 3 or len(name) > 60:
        return True
    return bool(_JUNK.search(name.lower()))


# ---------------------------------------------------------------------------
# drugs
# ---------------------------------------------------------------------------

def build_drugs(skip_brands: bool = False) -> dict:
    with httpx.Client(follow_redirects=True) as client:
        ing = _get(client, f"{RXNAV}/allconcepts.json", {"tty": "IN"})
        ingredients = ing["minConceptGroup"]["minConcept"]
        print(f"  RxNorm ingredients fetched: {len(ingredients)}")

        entries: dict[str, dict] = {}
        for c in ingredients:
            name = c["name"].strip()
            if looks_like_junk(name):
                continue
            entries[c["rxcui"]] = {
                "id": f"RXCUI:{c['rxcui']}",
                "kind": "drug",
                "name": name,
                "synonyms": [],
            }
        print(f"  ingredients kept after junk filter: {len(entries)}")

        if skip_brands:
            brands_mapped = 0
        else:
            bn = _get(client, f"{RXNAV}/allconcepts.json", {"tty": "BN"})
            brands = [
                b for b in bn["minConceptGroup"]["minConcept"]
                if not looks_like_junk(b["name"])
            ]
            print(f"  brand names to resolve: {len(brands)}")

            def resolve(b: dict) -> tuple[str, str] | None:
                """Brand name -> its ingredient rxcui."""
                try:
                    data = _get(
                        client, f"{RXNAV}/rxcui/{b['rxcui']}/related.json", {"tty": "IN"}
                    )
                except Exception:
                    return None
                for grp in (data or {}).get("relatedGroup", {}).get("conceptGroup", []):
                    for prop in grp.get("conceptProperties", []) or []:
                        return (prop["rxcui"], b["name"].strip())
                return None

            brands_mapped = 0
            with ThreadPoolExecutor(max_workers=8) as pool:
                for i, res in enumerate(pool.map(resolve, brands), 1):
                    if i % 500 == 0:
                        print(f"    resolved {i}/{len(brands)} brands")
                    if not res:
                        continue
                    rxcui, brand = res
                    if rxcui in entries and brand not in entries[rxcui]["synonyms"]:
                        entries[rxcui]["synonyms"].append(brand)
                        brands_mapped += 1
            print(f"  brand synonyms attached: {brands_mapped}")

    return {
        "kind": "drug",
        "built_at": datetime.now(timezone.utc).isoformat(),
        "source": "RxNorm via RxNav public API (public domain)",
        "stats": {"entries": len(entries), "brand_synonyms": brands_mapped},
        "entries": sorted(entries.values(), key=lambda e: e["id"]),
    }


# ---------------------------------------------------------------------------
# diseases (MONDO)
# ---------------------------------------------------------------------------

_ID = re.compile(r"MONDO:\d+")
_SYN = re.compile(r'^synonym: "(.+?)" (EXACT|NARROW|BROAD|RELATED)')


def build_diseases() -> dict:
    print("  downloading MONDO ...")
    with httpx.Client(follow_redirects=True, timeout=300) as client:
        text = client.get(MONDO_URL).text
    print(f"  MONDO downloaded: {len(text) / 1e6:.1f} MB")

    entries: list[dict] = []
    cur: dict | None = None
    obsolete = False
    for line in text.splitlines():
        if line == "[Term]":
            if cur and not obsolete and cur.get("name"):
                entries.append(cur)
            cur, obsolete = (
                {"kind": "disease", "synonyms": [], "parents": [], "xrefs": []},
                False,
            )
            continue
        if cur is None:
            continue
        if line.startswith("id: MONDO:"):
            cur["id"] = line[4:].strip()
        elif line.startswith("id: "):
            cur = None                       # imported term from another ontology
        elif line.startswith("name: "):
            cur["name"] = line[6:].strip()
        elif line.startswith("is_obsolete: true"):
            obsolete = True
        elif line.startswith("is_a: MONDO:"):
            # Immediate superclass. Needed because evidence for a repurposing
            # signal splits across ontology levels: papers say "pulmonary
            # hypertension" where trials say "pulmonary arterial hypertension",
            # and without roll-up neither level accumulates enough to pass a gate.
            cur.setdefault("parents", []).append(_ID.match(line[6:]).group(0))
        elif line.startswith("xref: "):
            # Cross-references to EFO, MeSH, UMLS, DOID, OMIM and friends.
            # These are how an external indication reference reaches a
            # canonical MONDO id without name matching.
            ref = line[6:].split("{")[0].split("!")[0].strip()
            if ref:
                cur.setdefault("xrefs", []).append(ref)
        elif line.startswith("synonym: "):
            m = _SYN.match(line)
            if m and m.group(2) == "EXACT":
                cur["synonyms"].append(m.group(1).strip())
    if cur and not obsolete and cur.get("name") and cur.get("id"):
        entries.append(cur)

    entries = [e for e in entries if e.get("id") and not e["name"].startswith("obsolete")]
    return {
        "kind": "disease",
        "built_at": datetime.now(timezone.utc).isoformat(),
        "source": "MONDO Disease Ontology (CC-BY 4.0)",
        "stats": {"entries": len(entries)},
        "entries": entries,
    }


# ---------------------------------------------------------------------------
# genes (HGNC)
# ---------------------------------------------------------------------------

def build_genes() -> dict:
    print("  downloading HGNC ...")
    with httpx.Client(follow_redirects=True, timeout=300) as client:
        text = client.get(HGNC_URL).text
    lines = text.splitlines()
    header = lines[0].split("\t")
    idx = {name: i for i, name in enumerate(header)}
    entries = []
    for line in lines[1:]:
        f = line.split("\t")
        if len(f) < len(header):
            continue
        if f[idx["status"]] != "Approved":
            continue
        symbol = f[idx["symbol"]].strip()
        if not symbol:
            continue
        syns: list[str] = []
        for col in ("alias_symbol", "prev_symbol"):
            raw = f[idx[col]].strip().strip('"')
            syns.extend(s for s in raw.split("|") if s)
        entries.append(
            {
                "id": f[idx["hgnc_id"]],
                "kind": "gene",
                "name": symbol,
                "long_name": f[idx["name"]],
                "synonyms": sorted(set(syns)),
            }
        )
    return {
        "kind": "gene",
        "built_at": datetime.now(timezone.utc).isoformat(),
        "source": "HGNC complete set",
        "stats": {"entries": len(entries)},
        "entries": entries,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-brands", action="store_true", help="skip slow BN->IN resolution")
    ap.add_argument("--only", choices=["drugs", "diseases", "genes"], default=None)
    args = ap.parse_args()

    jobs = {
        "drugs": lambda: build_drugs(args.skip_brands),
        "diseases": build_diseases,
        "genes": build_genes,
    }
    if args.only:
        jobs = {args.only: jobs[args.only]}

    for name, fn in jobs.items():
        print(f"[{name}] building ...")
        t0 = time.time()
        payload = fn()
        out = REFERENCE / f"{name}.json"
        out.write_text(json.dumps(payload), encoding="utf-8")
        print(
            f"[{name}] wrote {out} :: {payload['stats']} "
            f"({out.stat().st_size / 1e6:.1f} MB, {time.time() - t0:.0f}s)"
        )


if __name__ == "__main__":
    main()

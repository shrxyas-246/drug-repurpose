"""Multiple-testing correction and independence weighting.

We test thousands of drug-disease pairs at once. At p < 0.05 across 10,000
pairs, 500 false positives are expected by construction - which is precisely the
"looks impressive, means nothing" failure this project is built to avoid. The
Benjamini-Hochberg procedure controls the false discovery rate instead of the
family-wise error rate, which is the right trade for a triage system: we accept a
known fraction of false leads rather than suppressing everything.

Independence weighting addresses a different inflation: five papers from the same
laboratory are not five independent observations. Overlap in authors and
institutions discounts the effective evidence count.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..models import Evidence


def benjamini_hochberg(p_values: list[float]) -> list[float]:
    """Return BH-adjusted q-values, in the input order.

    Standard step-up procedure: sort ascending, scale each by m/rank, then
    enforce monotonicity from the largest p downward so q-values never decrease.
    """
    m = len(p_values)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: p_values[i])
    q = [0.0] * m
    prev = 1.0
    for rank, idx in enumerate(reversed(order), start=1):
        i_rank = m - rank + 1                       # 1-based rank of this p-value
        value = min(prev, p_values[idx] * m / i_rank)
        q[idx] = min(1.0, value)
        prev = q[idx]
    return q


# ---------------------------------------------------------------------------
# independence weighting
# ---------------------------------------------------------------------------

_INSTITUTION_HINT = re.compile(
    r"(universit\w+|institut\w*|hospital|college|school|center|centre|"
    r"laborator\w+|clinic|foundation|academy|trust|inc\.|ltd|gmbh|pharma\w*)",
    re.IGNORECASE,
)


def canonical_institution(raw: str) -> str:
    """Reduce a messy affiliation string to a comparable key.

    Affiliations carry departments, addresses and emails; the segment naming the
    organisation is the part worth comparing.
    """
    for part in re.split(r"[,;]", raw):
        part = part.strip()
        if _INSTITUTION_HINT.search(part):
            return re.sub(r"\s+", " ", part.lower())
    return re.sub(r"\s+", " ", raw.strip().lower())[:80]


def canonical_author(raw: str) -> str:
    return re.sub(r"[^a-z ]", "", raw.lower()).strip()


@dataclass
class IndependenceResult:
    n_documents: int
    n_author_groups: int
    n_institutions: int
    effective_n: float
    weight: float            # effective_n / n_documents, in (0, 1]
    note: str = ""


def effective_evidence_count(evidence: list[Evidence]) -> IndependenceResult:
    """Discount evidence that shares authors or institutions.

    Documents are clustered by shared author or shared institution (single-link).
    The effective count is the number of clusters, plus a small credit for extra
    documents inside a cluster - repetition from one group is worth something,
    just much less than independent replication.
    """
    n = len(evidence)
    if n == 0:
        return IndependenceResult(0, 0, 0, 0.0, 1.0, "no evidence")

    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    author_owner: dict[str, int] = {}
    inst_owner: dict[str, int] = {}
    all_authors: set[str] = set()
    all_insts: set[str] = set()

    for i, ev in enumerate(evidence):
        for a in ev.authors:
            key = canonical_author(a)
            if not key:
                continue
            all_authors.add(key)
            if key in author_owner:
                union(author_owner[key], i)
            else:
                author_owner[key] = i
        for inst in ev.institutions:
            key = canonical_institution(inst)
            if not key:
                continue
            all_insts.add(key)
            if key in inst_owner:
                union(inst_owner[key], i)
            else:
                inst_owner[key] = i

    clusters: dict[int, int] = {}
    for i in range(n):
        root = find(i)
        clusters[root] = clusters.get(root, 0) + 1

    k = len(clusters)
    # each cluster contributes 1, plus sqrt-damped credit for its repeats
    extra = sum((size - 1) ** 0.5 for size in clusters.values())
    effective = min(float(n), k + 0.5 * extra)

    return IndependenceResult(
        n_documents=n,
        n_author_groups=k,
        n_institutions=len(all_insts),
        effective_n=effective,
        weight=effective / n,
        note=f"{n} documents collapse into {k} independent group(s)",
    )

"""Historical repurposing cases used to validate the detector.

Rules that keep this honest:

* **The corpus is swept on the drug only.** Never on the target disease. If the
  sweep query named the disease, we would be handing the detector the answer and
  then congratulating it for finding it. The drug is the watchlist entry; the
  disease has to emerge from co-mention.
* **Control drugs are swept alongside.** Without them the denominator is one
  drug's literature and "false positives" means nothing. Controls are ordinary
  widely-studied drugs with no relationship to the target indications.
* **Recognition dates are public regulatory milestones**, listed with their
  basis so a reviewer can check them.
* A case is *recovered* only if the pair surfaces strictly before the
  recognition date, using only evidence published on or before the cutoff.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


def _d(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)


@dataclass
class HistoricalCase:
    key: str
    drug_terms: list[str]              # sweep terms - the watchlist entry
    drug_name: str                     # resolved against the drug vocabulary
    disease_name: str                  # resolved against MONDO
    disease_aliases: list[str]         # accepted alternative MONDO labels
    recognition_date: datetime
    recognition_basis: str
    cutoffs: list[datetime]
    notes: str = ""

    @property
    def label(self) -> str:
        return f"{self.drug_name} -> {self.disease_name}"


# Ordinary, heavily-studied drugs used to pad the denominator. None of them has
# a relationship to the target indications above.
CONTROL_DRUGS: list[list[str]] = [
    ["atorvastatin"],
    ["omeprazole"],
    ["amoxicillin"],
    ["furosemide"],
    ["levothyroxine"],
    ["ibuprofen"],
    ["warfarin"],
    ["ciprofloxacin"],
]


def _yearly(start: str, end: str) -> list[datetime]:
    """31 December of each year in [start, end], plus the end date itself."""
    y0, y1 = int(start[:4]), int(end[:4])
    out = [_d(f"{y}-12-31") for y in range(y0, y1)]
    out.append(_d(end))
    return out


CASES: dict[str, HistoricalCase] = {
    "sildenafil_pah": HistoricalCase(
        key="sildenafil_pah",
        drug_terms=["sildenafil", "Viagra"],
        drug_name="sildenafil",
        disease_name="pulmonary arterial hypertension",
        disease_aliases=["pulmonary hypertension", "idiopathic pulmonary arterial hypertension"],
        recognition_date=_d("2005-06-06"),
        recognition_basis="FDA approval of Revatio for PAH, June 2005",
        cutoffs=_yearly("1998-12-31", "2005-06-01"),
        notes=(
            "Approved for erectile dysfunction in 1998; the PAH signal built "
            "through case reports and small studies from roughly 2000 onward."
        ),
    ),
    "thalidomide_myeloma": HistoricalCase(
        key="thalidomide_myeloma",
        drug_terms=["thalidomide"],
        drug_name="thalidomide",
        disease_name="multiple myeloma",
        disease_aliases=["plasma cell myeloma"],
        recognition_date=_d("2006-05-26"),
        recognition_basis="FDA approval of thalidomide for multiple myeloma, May 2006",
        cutoffs=_yearly("1997-12-31", "2006-05-01"),
        notes=(
            "The pivotal report is Singhal et al., NEJM 1999. A detector frozen "
            "before 1999 should NOT recover this - there was nothing to find."
        ),
    ),
    "dmf_ms": HistoricalCase(
        key="dmf_ms",
        drug_terms=["dimethyl fumarate", "fumaric acid ester", "BG-12"],
        drug_name="dimethyl fumarate",
        disease_name="multiple sclerosis",
        disease_aliases=["relapsing-remitting multiple sclerosis"],
        recognition_date=_d("2013-03-27"),
        recognition_basis="FDA approval of Tecfidera for relapsing MS, March 2013",
        cutoffs=_yearly("2004-12-31", "2013-03-01"),
        notes="Used for psoriasis in Germany from 1994; the MS signal emerges from ~2006.",
    ),
    "tocilizumab_covid": HistoricalCase(
        key="tocilizumab_covid",
        drug_terms=["tocilizumab", "Actemra"],
        drug_name="tocilizumab",
        disease_name="COVID-19",
        disease_aliases=["COVID-19", "severe acute respiratory syndrome"],
        recognition_date=_d("2021-06-24"),
        recognition_basis="FDA emergency use authorisation for COVID-19, June 2021",
        cutoffs=[
            _d("2020-03-31"), _d("2020-06-30"), _d("2020-09-30"),
            _d("2020-12-31"), _d("2021-03-31"), _d("2021-06-01"),
        ],
        notes=(
            "A compressed, modern case: months rather than years, and heavy "
            "preprint traffic. Tests the velocity path rather than the slow one."
        ),
    ),
}


@dataclass
class CaseOutcome:
    """What the detector did on one case. Includes the misses."""

    case: HistoricalCase
    per_cutoff: list[dict] = field(default_factory=list)
    first_surfaced_at: datetime | None = None
    first_surfaced_rank: int | None = None
    days_before_recognition: int | None = None
    recovered: bool = False
    resolution_error: str = ""

    def to_json(self) -> dict:
        return {
            "case": self.case.key,
            "label": self.case.label,
            "recognition_date": self.case.recognition_date.date().isoformat(),
            "recognition_basis": self.case.recognition_basis,
            "recovered": self.recovered,
            "first_surfaced_at": (
                self.first_surfaced_at.date().isoformat() if self.first_surfaced_at else None
            ),
            "first_surfaced_rank": self.first_surfaced_rank,
            "days_before_recognition": self.days_before_recognition,
            "resolution_error": self.resolution_error,
            "per_cutoff": self.per_cutoff,
        }

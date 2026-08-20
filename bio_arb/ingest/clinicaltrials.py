"""ClinicalTrials.gov v2 adapter.

Trials are the strongest "clinical momentum" evidence and a genuinely distinct
source type from literature. Time-freezing uses StudyFirstPostDate, i.e. the day
the registration became public - the honest cutoff for "what could a watcher
have known on date D".
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterator

from ..models import Evidence, SourceType
from .base import HttpClient, TopicQuery, parse_date, within_cutoff

BASE = "https://clinicaltrials.gov/api/v2/studies"

PHASE_RANK = {
    "EARLY_PHASE1": 1,
    "PHASE1": 1,
    "PHASE1_PHASE2": 2,
    "PHASE2": 2,
    "PHASE2_PHASE3": 3,
    "PHASE3": 4,
    "PHASE4": 5,
    "NA": 0,
}


class ClinicalTrialsAdapter:
    name = "clinicaltrials"
    source_type = SourceType.TRIAL
    supports_as_of = True

    def __init__(self, client: HttpClient, page_size: int = 100) -> None:
        # See HttpClient.sibling: the registry rejects custom User-Agent headers.
        self.client = client.sibling(set_user_agent=False) if client.set_user_agent else client
        self.page_size = page_size

    def fetch(
        self,
        query: TopicQuery,
        as_of: datetime | None = None,
        limit: int = 200,
    ) -> Iterator[Evidence]:
        term = " OR ".join(f'"{t}"' for t in query.terms if t.strip())
        return self._fetch(term, as_of=as_of, limit=limit)

    def _fetch(
        self, term: str, as_of: datetime | None, limit: int
    ) -> Iterator[Evidence]:
        cutoff = (as_of or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        params: dict[str, Any] = {
            "query.term": term,
            "filter.advanced": f"AREA[StudyFirstPostDate]RANGE[MIN,{cutoff}]",
            "pageSize": str(min(self.page_size, limit)),
            "countTotal": "true",
        }
        seen = 0
        while seen < limit:
            data = self.client.get_json(BASE, params)
            studies = data.get("studies", []) or []
            if not studies:
                return
            for st in studies:
                ev = self._to_evidence(st)
                if ev is None or not within_cutoff(ev.published_at, as_of):
                    continue
                seen += 1
                yield ev
                if seen >= limit:
                    return
            token = data.get("nextPageToken")
            if not token:
                return
            params = dict(params, pageToken=token)

    def fetch_all_terms(
        self,
        terms: list[str],
        as_of: datetime | None = None,
        limit: int = 25,
    ) -> Iterator[Evidence]:
        """Studies matching EVERY term - used for pair-focused lookups.

        `fetch` OR-joins its terms because a topic sweep wants breadth. A pair
        lookup wants the intersection, and building it by handing "drug AND
        disease" to `fetch` produced a single quoted phrase that matched
        nothing, which silently zeroed clinical momentum for every pair.
        """
        clause = " AND ".join(
            chr(34) + t.strip() + chr(34) for t in terms if t.strip()
        )
        return self._fetch(clause, as_of=as_of, limit=limit)

    def _to_evidence(self, study: dict[str, Any]) -> Evidence | None:
        proto = study.get("protocolSection", {})
        ident = proto.get("identificationModule", {})
        nct = ident.get("nctId")
        if not nct:
            return None

        status = proto.get("statusModule", {})
        posted = parse_date((status.get("studyFirstPostDateStruct") or {}).get("date"))
        if posted is None:
            return None

        conditions = (proto.get("conditionsModule", {}) or {}).get("conditions", []) or []
        interventions = [
            i.get("name", "")
            for i in (proto.get("armsInterventionsModule", {}) or {}).get("interventions", [])
            or []
            if i.get("name")
        ]
        phases = (proto.get("designModule", {}) or {}).get("phases", []) or []
        summary = (proto.get("descriptionModule", {}) or {}).get("briefSummary", "") or ""
        title = ident.get("officialTitle") or ident.get("briefTitle") or nct

        sponsors = proto.get("sponsorCollaboratorsModule", {}) or {}
        lead = (sponsors.get("leadSponsor") or {}).get("name", "")
        collaborators = [
            c.get("name", "") for c in sponsors.get("collaborators", []) or [] if c.get("name")
        ]

        # Registry fields are structured; feed them into the text so the same
        # normaliser runs over trials and papers alike, but keep the structured
        # lists in meta so scoring can use them without re-parsing prose.
        body = " ".join(
            [
                summary,
                "Conditions: " + "; ".join(conditions) + ".",
                "Interventions: " + "; ".join(interventions) + ".",
            ]
        ).strip()

        return Evidence(
            source_type=SourceType.TRIAL,
            source_id=nct,
            title=title,
            abstract=body,
            published_at=posted,
            url=f"https://clinicaltrials.gov/study/{nct}",
            venue="ClinicalTrials.gov",
            authors=[],
            institutions=[n for n in [lead, *collaborators] if n],
            meta={
                "phases": phases,
                "phase_rank": max((PHASE_RANK.get(p, 0) for p in phases), default=0),
                "overall_status": status.get("overallStatus", ""),
                "conditions": conditions,
                "interventions": interventions,
                "enrollment": (
                    (proto.get("designModule", {}) or {}).get("enrollmentInfo", {}) or {}
                ).get("count"),
            },
        )

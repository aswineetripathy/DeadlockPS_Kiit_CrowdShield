"""
Citizen and marshal incident reports (PRD §10.1, §11.3) — the record itself.

A report arrives already zone-tagged and self-categorised by the reporter
(the Companion app's Report screen, PRD §10.1); this module's job is
storage and the status workflow (`new` -> `acknowledged` -> `resolved`).
AI-driven deduplication into `cluster_id`s and free-text normalisation
(PRD §8.3, "twelve reports... collapse into one incident with corroboration
count 12") are Phase 6's AI layer — every report is its own `Incident` here,
`cluster_id` unset, `corroboration_count` fixed at 1. That is an honest
subset of the eventual behaviour, not a fake version of it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from app.schemas import Incident, IncidentCreate, IncidentStatus


class IncidentStore:
    def __init__(self) -> None:
        self._incidents: dict[str, Incident] = {}

    def reset(self) -> None:
        self._incidents.clear()

    def create(self, body: IncidentCreate) -> Incident:
        incident = Incident(
            zone_id=body.zone_id,
            category=body.category,
            reported_by_role=body.reported_by_role,
            raw_text=body.raw_text,
            lang=body.lang,
        )
        self._incidents[incident.id] = incident
        return incident

    def list(self) -> list[Incident]:
        return sorted(self._incidents.values(), key=lambda i: i.reported_at, reverse=True)

    def get(self, incident_id: str) -> Optional[Incident]:
        return self._incidents.get(incident_id)

    def set_status(self, incident_id: str, status: IncidentStatus) -> Optional[Incident]:
        incident = self._incidents.get(incident_id)
        if incident is None:
            return None
        incident.status = status
        incident.updated_at = datetime.now(timezone.utc)
        return incident

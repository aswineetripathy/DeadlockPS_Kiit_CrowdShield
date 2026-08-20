"""
Citizen and marshal incident reports — the record, and what a corroborated
cluster of them is worth to the risk engine (PRD §10.1, §11.3, §8.3).

A report arrives already zone-tagged and self-categorised by the reporter (the
Companion app's Report screen, PRD §10.1). Two things happen to it here.

**It is clustered.** PRD §8.3: "twelve reports of 'barricade broke near the
prasad counter' collapse into one incident with corroboration count 12".
Collapsing needs a dedup key — a stable slug for *what* is being reported —
which `app/ai/reports.py` produces, from the model where credentials allow and
from zone-plus-category where they do not. Either way every incident records
which, because the two are very different claims.

**A corroborated surge becomes an Observation.** The same PRD line calls the
corroboration count "itself a strong signal" that "gets weighted into CRS as a
manual-modality observation". So a cluster that clears the threshold emits an
`Observation(modality="manual")` every tick while it is fresh, through the
same door every sensing lane uses. It carries **only a jostle fraction** —
nothing else. A crowd cannot report its own density in persons per square
metre, and inventing one from a headcount of complaints would be the exact
failure this project keeps refusing to commit. What people *can* report is
that they are packed in and being pushed, which is J, a first-class CRS
factor.

Only `crowd_surge` reports produce one. A barricade report is at least as
important, but what it describes is a passage state the twin models directly,
not a fluctuation in the crowd — mapping it onto jostle would be putting a
number where an observation does not exist.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from app.config import AIIncidentsConfig
from app.schemas import Incident, IncidentCreate, IncidentStatus, NormalisedReport, Observation

MANUAL_SOURCE_ID = "reports"

_SEVERITY_ORDER = {"info": 0, "advisory": 1, "urgent": 2}


@dataclass
class _Cluster:
    """Reports of the same thing in the same place, and when they arrived."""

    incident_id: str
    zone_id: str
    dedup_key: str
    opened_at_sim_min: float
    last_at_sim_min: float
    count: int = 1
    categories: set[str] = field(default_factory=set)


class IncidentStore:
    def __init__(self, cfg: Optional[AIIncidentsConfig] = None) -> None:
        self._incidents: dict[str, Incident] = {}
        self._clusters: dict[str, _Cluster] = {}  # cluster_id -> cluster
        self.cfg = cfg

    def reset(self) -> None:
        self._incidents.clear()
        self._clusters.clear()

    # -- Ingest ------------------------------------------------------------

    def create(
        self,
        body: IncidentCreate,
        normalised: Optional[NormalisedReport] = None,
        sim_t_min: float = 0.0,
    ) -> Incident:
        """File a report.

        With no `normalised`, this is exactly what it has always been: one
        report, one incident, no cluster. With one, the report joins an open
        cluster for the same thing in the same zone if there is a live one,
        and the returned `Incident` is that cluster with its corroboration
        count raised — which is why the endpoint returns an incident the
        caller may already have seen.
        """
        if normalised is None:
            incident = Incident(
                zone_id=body.zone_id,
                category=body.category,
                reported_by_role=body.reported_by_role,
                raw_text=body.raw_text,
                lang=body.lang,
                reported_at_sim_min=sim_t_min,
            )
            self._incidents[incident.id] = incident
            return incident

        existing = self._open_cluster(body.zone_id, normalised.dedup_key, sim_t_min)
        if existing is not None:
            return self._corroborate(existing, body, normalised, sim_t_min)

        cluster_id = f"{body.zone_id}:{normalised.dedup_key}"
        incident = Incident(
            zone_id=body.zone_id,
            category=normalised.category,
            severity=normalised.severity,
            reported_by_role=body.reported_by_role,
            raw_text=body.raw_text,
            lang=body.lang,
            cluster_id=cluster_id,
            summary=normalised.summary_en,
            entities=normalised.entities,
            normalised_by=normalised.source,
            reported_at_sim_min=sim_t_min,
        )
        self._incidents[incident.id] = incident
        self._clusters[cluster_id] = _Cluster(
            incident_id=incident.id,
            zone_id=body.zone_id,
            dedup_key=normalised.dedup_key,
            opened_at_sim_min=sim_t_min,
            last_at_sim_min=sim_t_min,
            categories={normalised.category},
        )
        return incident

    def _open_cluster(self, zone_id: str, dedup_key: str, sim_t_min: float) -> Optional[_Cluster]:
        cluster = self._clusters.get(f"{zone_id}:{dedup_key}")
        if cluster is None:
            return None
        incident = self._incidents.get(cluster.incident_id)
        if incident is None or incident.status == "resolved":
            return None  # resolved: the next report is a new event, not more of the old one
        if self.cfg is not None and sim_t_min - cluster.last_at_sim_min > self.cfg.cluster_window_minutes:
            return None
        return cluster

    def _corroborate(
        self,
        cluster: _Cluster,
        body: IncidentCreate,
        normalised: NormalisedReport,
        sim_t_min: float,
    ) -> Incident:
        incident = self._incidents[cluster.incident_id]
        cluster.count += 1
        cluster.last_at_sim_min = sim_t_min
        cluster.categories.add(normalised.category)
        incident.corroboration_count = cluster.count
        incident.updated_at = datetime.now(timezone.utc)
        # Severity only ever ratchets up. Twelve people reporting the same
        # thing is not weaker evidence than one, and a later calm-sounding
        # report should not talk the record down.
        if _SEVERITY_ORDER[normalised.severity] > _SEVERITY_ORDER[incident.severity]:
            incident.severity = normalised.severity
        if body.reported_by_role == "marshal":
            incident.reported_by_role = "marshal"  # a verified on-ground report outranks a citizen one
        return incident

    # -- Read --------------------------------------------------------------

    def get(self, incident_id: str) -> Optional[Incident]:
        return self._incidents.get(incident_id)

    def list(self) -> list[Incident]:
        return sorted(self._incidents.values(), key=lambda i: i.reported_at, reverse=True)

    def set_status(self, incident_id: str, status: IncidentStatus) -> Optional[Incident]:
        incident = self._incidents.get(incident_id)
        if incident is None:
            return None
        incident.status = status
        incident.updated_at = datetime.now(timezone.utc)
        return incident

    # -- The manual sensing lane (PRD §8.3) --------------------------------

    def manual_observations(self, ts: datetime, sim_t_min: float) -> list[Observation]:
        """One Observation per corroborated, still-fresh crowd-surge cluster.

        Emitted every tick rather than once, because a cluster is a *standing*
        report of conditions, not an event: fusion decays a source by age with
        a 30-second time constant, so a one-shot observation would be gone
        before the next forecast ran. It expires with the cluster window, and
        the moment an operator resolves the incident it stops — which is the
        correct meaning of "resolved".
        """
        if self.cfg is None:
            return []
        cfg = self.cfg
        out: list[Observation] = []
        for cluster in self._clusters.values():
            if cluster.count < cfg.min_reports_for_signal:
                continue
            if sim_t_min - cluster.last_at_sim_min > cfg.cluster_window_minutes:
                continue
            incident = self._incidents.get(cluster.incident_id)
            if incident is None or incident.status == "resolved" or incident.category != "crowd_surge":
                continue
            jostle = min(1.0, cluster.count / cfg.reports_for_full_jostle)
            out.append(
                Observation(
                    zone_id=cluster.zone_id,
                    source_id=MANUAL_SOURCE_ID,
                    modality="manual",
                    ts=ts,
                    motion_mix={"jostling": round(jostle, 4), "walking": round(1.0 - jostle, 4), "still": 0.0},
                    coverage=cfg.coverage,
                    confidence=cfg.confidence,
                )
            )
        return out

    def clusters(self) -> list[dict]:
        """Cluster state, for the Incidents view and the after-action report."""
        return sorted(
            (
                {
                    "cluster_id": f"{c.zone_id}:{c.dedup_key}",
                    "zone_id": c.zone_id,
                    "dedup_key": c.dedup_key,
                    "reports": c.count,
                    "opened_at_sim_min": round(c.opened_at_sim_min, 2),
                    "last_at_sim_min": round(c.last_at_sim_min, 2),
                }
                for c in self._clusters.values()
            ),
            key=lambda c: c["reports"],
            reverse=True,
        )

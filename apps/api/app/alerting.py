"""
Alert gate and lifecycle (PRD §6.6).

An early-warning system that cries wolf gets switched off, so the constraint
that matters here is not "detect the crush" — the risk engine already does
that — it is "never fire when nothing is wrong". Three independent gates all
have to pass:

    Persistence     the condition holds for 3 consecutive ticks, which kills
                    single-frame CV glitches and GPS jitter.
    Corroboration   two independent modalities present and agreeing, or one
                    modality confident enough to stand alone. A camera
                    artefact and a GPS drift do not correlate; real crowds do.
                    This is the payoff for running more than one sensing lane.
    Hysteresis      escalate at the threshold, de-escalate only well below it
                    and only after a hold period, so an alert sitting on the
                    boundary does not flap.

The gate fires on `max(observed CRS, forecast peak CRS)`. Waiting for a
zone's *measured* score to reach Orange would mean warning an operator about
a corridor that is already dangerous — worth a couple of minutes. Firing on
the twin propagation's peak inside the horizon is what turns that into the
lead time PRD §6.5 promises, and the alert says which of the two raised it
(`basis`) so nobody mistakes a forecast for a measurement.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal, Optional

from app.config import Config
from app.risk import LEVEL_NAMES, ZoneForecast, raw_level
from app.schemas import Alert, ZoneState

AlertEventKind = Literal["opened", "updated", "closed"]


@dataclass(frozen=True)
class AlertEvent:
    kind: AlertEventKind
    alert: Alert


@dataclass
class _ZoneAlertState:
    condition_ticks: int = 0
    clear_ticks: int = 0
    alert: Optional[Alert] = None


class AlertEngine:
    """Owns the open-alert set and the per-zone gate counters."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._zones: dict[str, _ZoneAlertState] = {}
        self.closed: list[Alert] = []
        self._clear_ticks_required = max(
            1, round(cfg.alerting.min_deescalate_seconds / cfg.simulation.tick_seconds)
        )

    def reset(self) -> None:
        self._zones.clear()
        self.closed.clear()

    @property
    def active(self) -> list[Alert]:
        return [z.alert for z in self._zones.values() if z.alert is not None]

    def all_alerts(self) -> list[Alert]:
        return self.active + self.closed

    def get(self, alert_id: str) -> Optional[Alert]:
        for alert in self.all_alerts():
            if alert.id == alert_id:
                return alert
        return None

    # -- Gates -------------------------------------------------------------

    def corroboration(self, state: ZoneState) -> bool:
        """PRD §6.6. Either two independent modalities that agree, or a single
        source confident enough to be trusted alone. In Phase 2 the simulator
        is the only lane, so every zone passes on the second clause — and the
        first clause is already wired, so Phase 3's mesh and vision lanes
        raise the bar here without touching this file."""
        if len(set(state.sources)) >= 2 and state.modalities_agree:
            return True
        return state.confidence >= self.cfg.alerting.single_modality_confidence

    def _trigger_value(self, state: ZoneState, forecast: Optional[ZoneForecast]) -> tuple[float, str]:
        forecast_peak = forecast.peak_crs if forecast is not None else None
        if forecast_peak is not None and forecast_peak > state.crs:
            return forecast_peak, "forecast"
        return state.crs, "observed"

    # -- Per-tick evaluation ----------------------------------------------

    def evaluate(
        self,
        states: list[ZoneState],
        forecasts: dict[str, ZoneForecast],
        sim_t_min: float | None = None,
    ) -> list[AlertEvent]:
        events: list[AlertEvent] = []
        now = datetime.now(timezone.utc)
        a = self.cfg.alerting

        for state in states:
            zs = self._zones.setdefault(state.zone_id, _ZoneAlertState())
            forecast = forecasts.get(state.zone_id)
            crs, basis = self._trigger_value(state, forecast)

            in_time = state.ttc_min is not None and state.ttc_min <= a.ttc_alert_minutes
            condition = crs >= a.crs_alert_threshold and in_time and self.corroboration(state)

            if condition:
                zs.condition_ticks += 1
                zs.clear_ticks = 0
            else:
                zs.condition_ticks = 0
                zs.clear_ticks += 1

            if zs.alert is None:
                if zs.condition_ticks >= a.persistence_ticks:
                    zs.alert = self._open(state, forecast, crs, basis, now, sim_t_min)
                    events.append(AlertEvent("opened", zs.alert))
                continue

            # Open alert: close it only once the trigger value has sat a full
            # hysteresis band below the threshold for the hold period.
            cleared = crs < a.crs_alert_threshold - a.hysteresis_drop
            if cleared and zs.clear_ticks >= self._clear_ticks_required:
                alert = zs.alert
                alert.state = "closed"
                alert.closed_at = now
                alert.updated_at = now
                self.closed.append(alert)
                zs.alert = None
                events.append(AlertEvent("closed", alert))
            else:
                if not cleared:
                    zs.clear_ticks = 0
                if self._update(zs.alert, state, forecast, crs, basis, now):
                    events.append(AlertEvent("updated", zs.alert))
        return events

    # -- Alert construction ------------------------------------------------

    def _open(
        self,
        state: ZoneState,
        forecast: Optional[ZoneForecast],
        crs: float,
        basis: str,
        now: datetime,
        sim_t_min: float | None,
    ) -> Alert:
        return Alert(
            zone_id=state.zone_id,
            level=LEVEL_NAMES[raw_level(crs, self.cfg)],
            crs=round(crs, 1),
            crs_observed=round(state.crs, 1),
            crs_forecast=round(forecast.peak_crs, 1) if forecast else None,
            basis=basis,  # type: ignore[arg-type]
            ttc_min=round(state.ttc_min, 1) if state.ttc_min is not None else None,
            drivers=self._drivers(state, forecast, basis),
            confidence=round(state.confidence, 3),
            corroborated_by=sorted(set(state.sources)),
            opened_at=now,
            opened_at_sim_min=round(sim_t_min, 2) if sim_t_min is not None else None,
            updated_at=now,
        )

    def _update(
        self,
        alert: Alert,
        state: ZoneState,
        forecast: Optional[ZoneForecast],
        crs: float,
        basis: str,
        now: datetime,
    ) -> bool:
        """Refresh an open alert. Returns True when something an operator
        would care about moved — a level change, a meaningful CRS shift, or a
        minute gained or lost on the clock — so the WebSocket is not flooded
        with a message per tick per alert."""
        level = LEVEL_NAMES[raw_level(crs, self.cfg)]
        ttc = round(state.ttc_min, 1) if state.ttc_min is not None else None
        notable = (
            level != alert.level
            or abs(round(crs, 1) - alert.crs) >= 1.0
            or (ttc is None) != (alert.ttc_min is None)
            or (ttc is not None and alert.ttc_min is not None and abs(ttc - alert.ttc_min) >= 0.5)
        )

        alert.level = level
        alert.crs = round(crs, 1)
        alert.crs_observed = round(state.crs, 1)
        alert.crs_forecast = round(forecast.peak_crs, 1) if forecast else None
        alert.basis = basis  # type: ignore[assignment]
        alert.ttc_min = ttc
        alert.drivers = self._drivers(state, forecast, basis)
        alert.confidence = round(state.confidence, 3)
        alert.corroborated_by = sorted(set(state.sources))
        alert.updated_at = now
        return notable

    @staticmethod
    def _drivers(state: ZoneState, forecast: Optional[ZoneForecast], basis: str) -> dict[str, float]:
        """A forecast alert explains the future it is warning about, not the
        calm present — the decomposition shown is the one at the predicted
        threshold crossing. An observed alert explains right now."""
        if basis == "forecast" and forecast is not None and forecast.drivers_at_crossing:
            source = forecast.drivers_at_crossing
        else:
            source = state.drivers
        return {k: round(v, 4) for k, v in source.items()}

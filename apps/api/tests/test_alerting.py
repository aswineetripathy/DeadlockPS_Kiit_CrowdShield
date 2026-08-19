"""Alert gate: persistence, corroboration, hysteresis, and the lifecycle."""

import pytest

from app.alerting import AlertEngine
from app.risk import ZoneForecast
from app.schemas import ZoneState

DRIVERS = {"density": 0.25, "pressure": 0.45, "compression": 0.2, "counterflow": 0.05, "rate": 0.03, "jostle": 0.02}


def zone(crs=70.0, ttc=5.0, sources=("sim",), confidence=1.0, agree=False, level="orange") -> ZoneState:
    return ZoneState(
        zone_id="Z05",
        crs=crs,
        level=level,
        ttc_min=ttc,
        drivers=dict(DRIVERS),
        confidence=confidence,
        modalities_agree=agree,
        sources=list(sources),
    )


def forecast(peak=80.0, ttc=6.0) -> dict[str, ZoneForecast]:
    return {"Z05": ZoneForecast(ttc_min=ttc, peak_crs=peak, peak_at_min=9.0, drivers_at_crossing=dict(DRIVERS))}


def run(engine: AlertEngine, state: ZoneState, ticks: int, forecasts=None):
    events = []
    for _ in range(ticks):
        events += engine.evaluate([state], forecasts or {})
    return events


# -- Persistence -----------------------------------------------------------


def test_alert_needs_the_condition_to_persist(cfg):
    engine = AlertEngine(cfg)
    assert run(engine, zone(), cfg.alerting.persistence_ticks - 1) == []
    assert not engine.active

    events = run(engine, zone(), 1)
    assert [e.kind for e in events] == ["opened"]
    assert len(engine.active) == 1


def test_a_single_glitch_tick_never_opens_an_alert(cfg):
    """The reason the gate exists: one bad CV frame or one GPS jump must not
    reach an operator."""
    engine = AlertEngine(cfg)
    for _ in range(20):
        engine.evaluate([zone()], {})  # spike
        engine.evaluate([zone(crs=5.0, ttc=None, level="green")], {})  # back to normal
    assert engine.active == []


# -- The gate conditions ---------------------------------------------------


def test_a_high_score_with_no_time_pressure_does_not_alert(cfg):
    """Both halves of PRD §6.5 are required: CRS >= threshold *and* TTC <= 10."""
    engine = AlertEngine(cfg)
    run(engine, zone(crs=80.0, ttc=None), 10)
    assert engine.active == []


def test_imminent_but_low_risk_does_not_alert(cfg):
    engine = AlertEngine(cfg)
    run(engine, zone(crs=20.0, ttc=1.0, level="green"), 10)
    assert engine.active == []


def test_score_just_below_the_threshold_does_not_alert(cfg):
    engine = AlertEngine(cfg)
    run(engine, zone(crs=cfg.alerting.crs_alert_threshold - 0.1), 10)
    assert engine.active == []


# -- Corroboration ---------------------------------------------------------


def test_one_confident_source_is_enough(cfg):
    engine = AlertEngine(cfg)
    assert engine.corroboration(zone(sources=("sim",), confidence=cfg.alerting.single_modality_confidence))


def test_one_unconvincing_source_is_not(cfg):
    engine = AlertEngine(cfg)
    weak = zone(sources=("cam-east-corridor",), confidence=0.5)
    assert not engine.corroboration(weak)
    run(engine, weak, 10)
    assert engine.active == []


def test_two_agreeing_sources_corroborate_each_other(cfg):
    """A camera artefact and a GPS drift do not correlate. Real crowds do —
    which is the whole reason for running more than one sensing lane."""
    engine = AlertEngine(cfg)
    assert engine.corroboration(zone(sources=("mesh", "cam-east-corridor"), confidence=0.5, agree=True))


def test_two_sources_that_disagree_do_not(cfg):
    engine = AlertEngine(cfg)
    assert not engine.corroboration(zone(sources=("mesh", "cam-east-corridor"), confidence=0.5, agree=False))


# -- Forecast basis --------------------------------------------------------


def test_a_quiet_zone_with_a_dangerous_forecast_alerts_on_the_forecast(cfg):
    """The lead time in PRD §6.5 comes from here: by the time a corridor's
    own measured score reaches Orange, the warning is worth a couple of
    minutes rather than the ten the product promises."""
    engine = AlertEngine(cfg)
    calm = zone(crs=18.0, ttc=6.0, level="green")
    run(engine, calm, cfg.alerting.persistence_ticks, forecast(peak=80.0))

    alert = engine.active[0]
    assert alert.basis == "forecast"
    assert alert.crs == pytest.approx(80.0)
    assert alert.crs_observed == pytest.approx(18.0)
    assert alert.level == "red"  # the level of what is coming, not of what is


def test_a_forecast_alert_explains_the_future_it_is_warning_about(cfg):
    engine = AlertEngine(cfg)
    crossing_drivers = {"pressure": 0.5, "compression": 0.3, "density": 0.2}
    forecasts = {"Z05": ZoneForecast(ttc_min=6.0, peak_crs=80.0, peak_at_min=9.0, drivers_at_crossing=crossing_drivers)}
    run(engine, zone(crs=18.0, ttc=6.0, level="green"), cfg.alerting.persistence_ticks, forecasts)
    assert engine.active[0].drivers == pytest.approx(crossing_drivers)


def test_observed_risk_wins_when_it_is_worse_than_the_forecast(cfg):
    engine = AlertEngine(cfg)
    run(engine, zone(crs=88.0), cfg.alerting.persistence_ticks, forecast(peak=60.0))
    alert = engine.active[0]
    assert alert.basis == "observed"
    assert alert.crs == pytest.approx(88.0)


# -- Lifecycle -------------------------------------------------------------


def test_an_open_alert_tracks_the_zone(cfg):
    engine = AlertEngine(cfg)
    run(engine, zone(crs=60.0), cfg.alerting.persistence_ticks)
    engine.evaluate([zone(crs=85.0, level="red")], {})
    alert = engine.active[0]
    assert alert.crs == pytest.approx(85.0)
    assert alert.level == "red"


def test_updates_are_only_emitted_when_something_moved(cfg):
    engine = AlertEngine(cfg)
    run(engine, zone(crs=60.0), cfg.alerting.persistence_ticks)
    assert [e.kind for e in engine.evaluate([zone(crs=60.0)], {})] == []
    assert [e.kind for e in engine.evaluate([zone(crs=72.0)], {})] == ["updated"]


def test_closing_needs_both_the_hysteresis_margin_and_the_hold(cfg):
    engine = AlertEngine(cfg)
    run(engine, zone(crs=60.0), cfg.alerting.persistence_ticks)
    hold = round(cfg.alerting.min_deescalate_seconds / cfg.simulation.tick_seconds)

    # Inside the hysteresis band: stays open indefinitely.
    inside = zone(crs=cfg.alerting.crs_alert_threshold - 1.0, level="amber")
    run(engine, inside, hold * 2)
    assert len(engine.active) == 1

    # Below the band, but the hold has not elapsed.
    below = zone(crs=cfg.alerting.crs_alert_threshold - cfg.alerting.hysteresis_drop - 1.0, level="amber")
    run(engine, below, hold - 1)
    assert len(engine.active) == 1

    events = run(engine, below, 1)
    assert [e.kind for e in events] == ["closed"]
    assert engine.active == []
    assert engine.closed[0].state == "closed" and engine.closed[0].closed_at is not None


def test_a_closed_alert_stays_in_the_record(cfg):
    engine = AlertEngine(cfg)
    run(engine, zone(crs=60.0), cfg.alerting.persistence_ticks)
    run(engine, zone(crs=10.0, ttc=None, level="green"), 100)
    assert engine.active == []
    assert len(engine.all_alerts()) == 1
    assert engine.get(engine.closed[0].id) is not None


def test_reset_clears_everything(cfg):
    engine = AlertEngine(cfg)
    run(engine, zone(crs=60.0), cfg.alerting.persistence_ticks)
    engine.reset()
    assert engine.active == [] and engine.closed == []

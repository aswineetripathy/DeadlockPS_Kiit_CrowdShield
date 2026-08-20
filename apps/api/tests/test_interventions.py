"""The counterfactual intervention engine (PRD §7) — `app/interventions.py`.

D3, and therefore the tests that matter most. Three things are being checked:
that the enumerated action space is *legal* (nothing offered that the venue or
an operator cannot actually do), that the ranking is honest (venue-wide, not
flattering to the zone that was asked about), and that approving an option
does to the live venue exactly what the projection said it would.
"""

from __future__ import annotations

import pytest

from app.interventions import (
    apply_actions,
    arrival_scale_for,
    enumerate_actions,
    fallbacks_for,
    rank_score,
    touches,
)
from app.schemas import InterventionAction, OutcomeDelta, ProjectedOutcome
from tests.conftest import SCENARIO_PATH, build_pipeline

SURGE_T_MIN = 21.5  # just after the barricade collapses, where the alert is live


def at_surge():
    """A pipeline wound to the moment the operator is looking at the alert."""
    engine, pipeline = build_pipeline(SCENARIO_PATH)
    while engine.state.t_min < SURGE_T_MIN:
        pipeline.process_tick(engine.step())
    return engine, pipeline


@pytest.fixture(scope="module")
def surge():
    """Shared by the read-only tests. `recommend()` never mutates the live
    twin — which is itself asserted below — so they can safely share one."""
    return at_surge()


def action(cfg, type_, target, **params):
    """A bare action with no label — what PRD §7.3's Modify path posts."""
    return InterventionAction(type=type_, target=target, params=params, cost=cfg.interventions.cost.of(type_))


# ---------------------------------------------------------------------------
# The action space (PRD §7.1)
# ---------------------------------------------------------------------------


def test_the_collapsed_barricade_is_never_offered_as_a_relief_route(surge):
    """The single most important legality rule. At t=21 the East Corridor's
    onward passage is closed because it *failed*; `EdgeState == "closed"` does
    not distinguish that from a relief route that is merely unused, so an
    engine reading state alone would recommend "re-open Z05->Z06" — which is
    not an intervention, it is the barricade un-collapsing."""
    engine, pipeline = surge
    assert pipeline.twin.edges["Z05->Z06"].state == "closed"

    actions = enumerate_actions(pipeline.twin, "Z05", pipeline.cfg, reopenable=engine.relief_edges)
    assert not any(a.target == "Z05->Z06" for a in actions)
    # ...while the passages the venue was *built* closed are on the table.
    assert {"Z05->Z14", "Z04->Z10"} <= {a.target for a in actions if a.type == "DIVERT"}


def test_every_enumerated_action_actually_changes_the_venue(surge):
    """"Legal" has to mean "is a change". An option that opens an already-open
    gate would rank at exactly zero and take a slot on an operator's screen."""
    engine, pipeline = surge
    actions = enumerate_actions(pipeline.twin, "Z05", pipeline.cfg, reopenable=engine.relief_edges)
    assert actions

    for candidate in actions:
        scratch = pipeline.twin.clone()
        before = scratch.venue.model_dump_json()
        apply_actions(scratch, [candidate], pipeline.cfg)
        changed = scratch.venue.model_dump_json() != before
        # BROADCAST is the one action that acts on arrivals rather than on the
        # venue, so it is expected to leave the twin alone.
        assert changed == (candidate.type != "BROADCAST"), candidate


def test_the_action_space_covers_the_prd_repertoire(surge):
    """PRD §7.1 lists eight action types. Seven are reachable at the East
    Corridor; `OPEN_GATE` needs a closed non-emergency exit gate nearby, which
    the Service / Marshal Gate supplies."""
    engine, pipeline = surge
    types = {a.type for a in enumerate_actions(pipeline.twin, "Z05", pipeline.cfg, reopenable=engine.relief_edges)}
    assert types == {
        "CLOSE_GATE",
        "METER_GATE",
        "OPEN_GATE",
        "OPEN_EMERGENCY_EXIT",
        "ONE_WAY",
        "DIVERT",
        "DEPLOY_MARSHALS",
        "BROADCAST",
    }


def test_the_action_space_stays_readable_under_pressure(surge):
    """PRD §7.2 sizes the sweep at "~20 candidates". This is not an arbitrary
    cap: the list is scoped to what can plausibly affect the zone, and a sweep
    that enumerated the whole venue would be both slower and useless to an
    operator scanning it at 2 a.m."""
    engine, pipeline = surge
    actions = enumerate_actions(pipeline.twin, "Z05", pipeline.cfg, reopenable=engine.relief_edges)
    assert 12 <= len(actions) <= 30
    assert all(a.label for a in actions), "every action carries the instruction a marshal will read"


def test_every_action_carries_its_configured_operational_cost(surge):
    engine, pipeline = surge
    costs = pipeline.cfg.interventions.cost
    for a in enumerate_actions(pipeline.twin, "Z05", pipeline.cfg, reopenable=engine.relief_edges):
        assert a.cost == costs.of(a.type)


# ---------------------------------------------------------------------------
# Twin effects (PRD §7.1's second column)
# ---------------------------------------------------------------------------


def test_one_way_removes_counterflow_as_well_as_a_direction(twin, cfg):
    twin.edges["Z04->Z05"].counterflow_ratio = 0.35
    apply_actions(twin, [action(cfg, "ONE_WAY", "Z04->Z05", direction="rev")], cfg)
    assert twin.edges["Z04->Z05"].state == "one_way_rev"
    assert twin.edges["Z04->Z05"].counterflow_ratio == 0.0


def test_marshals_move_throughput_and_counterflow_by_the_configured_amounts(twin, cfg):
    """PRD §7.1: "+12% edge throughput, -20% kappa". The numbers are estimates
    from practice and live in config.yaml; what is tested here is that the
    configured number is the number actually applied."""
    twin.edges["Z04->Z05"].counterflow_ratio = 0.5
    before = twin.edge_capacity_pps(twin.edges["Z04->Z05"])
    ic = cfg.interventions

    apply_actions(twin, [action(cfg, "DEPLOY_MARSHALS", "Z05", marshals=8)], cfg)

    assert twin.edge_capacity_pps(twin.edges["Z04->Z05"]) == pytest.approx(before * (1 + ic.marshal_throughput_gain))
    assert twin.edges["Z04->Z05"].counterflow_ratio == pytest.approx(0.5 * (1 - ic.marshal_counterflow_drop))


def test_opening_an_emergency_exit_also_opens_the_way_to_it(twin, cfg):
    """A sink nobody can reach is not a sink. E3 serves the Assembly Ground,
    whose only link to the corridor starts closed."""
    assert twin.edges["Z05->Z14"].state == "closed"
    apply_actions(twin, [action(cfg, "OPEN_EMERGENCY_EXIT", "E3")], cfg)
    assert twin.gates["E3"].state == "open"
    assert twin.edges["Z05->Z14"].state == "open"


def test_metering_caps_a_gate_without_closing_it(twin, cfg):
    apply_actions(twin, [action(cfg, "METER_GATE", "G3", rate_pps=6.0)], cfg)
    assert twin.gates["G3"].state == "metered"
    assert twin.gate_capacity_pps(twin.gates["G3"]) == 6.0


def test_broadcast_slows_the_gates_that_feed_the_zone_and_no_others(twin, cfg):
    """PRD §7.1: "-10% arrival rate to zone". The bus convoy at G3 and the
    main entries all feed the East Corridor; the West Lawn entry does not."""
    scale = arrival_scale_for(twin, [action(cfg, "BROADCAST", "Z05")], cfg)
    drop = 1 - cfg.interventions.broadcast_arrival_drop
    assert scale == {"G1": pytest.approx(drop), "G2": pytest.approx(drop), "G3": pytest.approx(drop)}


def test_actions_that_would_fight_over_the_same_passage_are_detected(twin, cfg):
    """Pair formation must not combine two actions whose twin effects
    overwrite each other — "meter G3 to 6/s" plus "hold entry at G3" is not a
    combined intervention, it is one of them silently winning."""
    meter = action(cfg, "METER_GATE", "G3", rate_pps=6.0)
    close = action(cfg, "CLOSE_GATE", "G3")
    one_way = action(cfg, "ONE_WAY", "Z04->Z05", direction="rev")
    assert touches(twin, meter) & touches(twin, close)
    assert not (touches(twin, meter) & touches(twin, one_way))
    # Opening E3 also opens the passage to it, so it collides with diverting
    # through that same passage even though the two name different targets.
    assert touches(twin, action(cfg, "OPEN_EMERGENCY_EXIT", "E3")) & touches(
        twin, action(cfg, "DIVERT", "Z05->Z14")
    )


def test_redirection_is_a_fallback_not_an_extra_destination(twin, cfg):
    """`set_inbound_fallbacks` is only consulted by a population with nowhere
    left to go. Anything additive would send pilgrims backwards out of a
    perfectly healthy courtyard the moment an exit opened somewhere."""
    fallbacks = fallbacks_for(twin, [action(cfg, "OPEN_EMERGENCY_EXIT", "E3")])
    assert fallbacks["Z05"] == ["Z14"] and fallbacks["Z06"] == ["Z14"]

    engine, pipeline = build_pipeline(SCENARIO_PATH)
    engine.set_inbound_fallbacks(fallbacks)
    apply_actions(pipeline.twin, [action(cfg, "OPEN_EMERGENCY_EXIT", "E3")], cfg)
    for _ in range(300):  # 10 minutes, well before the barricade closes
        engine.step()
    # The Courtyard's way forward is open, so nobody was diverted out of it.
    assert engine.state.occupancy["Z14"]["inbound"] == 0.0
    assert engine.state.occupancy["Z07"]["inbound"] > 0.0


def test_making_a_corridor_outbound_only_turns_the_trapped_crowd_around(cfg):
    """The other half of the same mechanism, and the reason a crowd needs one:
    without an instruction, a blocked population does not spontaneously turn
    back — that is the crush. With one, it does."""
    engine, pipeline = at_surge()
    apply_actions(pipeline.twin, [action(cfg, "ONE_WAY", "Z04->Z05", direction="rev")], cfg)
    trapped = sum(engine.state.occupancy["Z05"].values())
    assert trapped > 100

    for _ in range(300):
        engine.step()
    assert sum(engine.state.occupancy["Z05"].values()) == pytest.approx(trapped, rel=0.05), (
        "with no fallback the corridor stays full — people keep facing forward"
    )

    engine.set_inbound_fallbacks(fallbacks_for(pipeline.twin, [action(cfg, "ONE_WAY", "Z04->Z05", direction="rev")]))
    for _ in range(300):
        engine.step()
    assert sum(engine.state.occupancy["Z05"].values()) < trapped * 0.1


# ---------------------------------------------------------------------------
# Ranking (PRD §7.2)
# ---------------------------------------------------------------------------


def test_the_ranking_function_follows_the_prd_sign_convention(cfg):
    base = ProjectedOutcome(peak_pressure=0.1, peak_exposed=1000.0, ttc_min=2.0)
    better = OutcomeDelta(peak_pressure_pct=-50.0, ttc_gained_min=5.0, exposed=-400.0)
    worse = OutcomeDelta(peak_pressure_pct=+50.0, ttc_gained_min=-5.0, exposed=+400.0)
    assert rank_score(base, better, cost=0.2, cfg=cfg) > 0
    assert rank_score(base, worse, cost=0.2, cfg=cfg) < 0


def test_a_cheaper_action_wins_a_tie(cfg):
    base = ProjectedOutcome(peak_pressure=0.1, peak_exposed=1000.0, ttc_min=2.0)
    delta = OutcomeDelta(peak_pressure_pct=-40.0, ttc_gained_min=3.0, exposed=-200.0)
    assert rank_score(base, delta, 0.2, cfg) > rank_score(base, delta, 0.7, cfg)


def test_ranking_is_venue_wide_so_moving_a_crush_upstream_cannot_win(cfg):
    """The failure this engine must not have. An action that fixes the zone
    the operator asked about by pushing the crowd into the next one improves
    `peak_pressure_zone_pct` and leaves `peak_pressure_pct` alone — and the
    ranking function only reads the second."""
    base = ProjectedOutcome(peak_pressure=0.1, peak_pressure_zone=0.1, peak_exposed=1000.0, ttc_min=2.0)
    displaced = OutcomeDelta(peak_pressure_pct=0.0, peak_pressure_zone_pct=-90.0, ttc_gained_min=0.0, exposed=0.0)
    genuine = OutcomeDelta(peak_pressure_pct=-90.0, peak_pressure_zone_pct=-90.0, ttc_gained_min=0.0, exposed=-900.0)
    assert rank_score(base, genuine, 0.5, cfg) > rank_score(base, displaced, 0.5, cfg)


# ---------------------------------------------------------------------------
# The sweep
# ---------------------------------------------------------------------------


def test_the_sweep_finds_relief_for_the_corridor_it_is_asked_about(surge):
    _, pipeline = surge
    result = pipeline.interventions.recommend("Z05")

    assert result.baseline.peak_crs_zone > 70, "the do-nothing projection should be dire"
    assert result.options, "an alerting corridor with four relief routes should have options"
    assert result.options[0].projected.peak_crs_zone < result.baseline.peak_crs_zone / 2


def test_options_are_ranked_and_none_of_them_makes_the_venue_worse(surge):
    _, pipeline = surge
    result = pipeline.interventions.recommend("Z05")
    scores = [o.score for o in result.options]
    assert scores == sorted(scores, reverse=True)
    assert [o.rank for o in result.options] == list(range(1, len(result.options) + 1))
    assert all(o.delta.peak_pressure_pct <= 0 for o in result.options)
    assert all(o.score >= pipeline.cfg.interventions.min_score for o in result.options)


def test_pairwise_combinations_are_evaluated(surge):
    """PRD §7.2: "also evaluate the top-3 pairwise combinations"."""
    _, pipeline = surge
    ic = pipeline.cfg.interventions
    result = pipeline.interventions.recommend("Z05")
    singles = len(enumerate_actions(pipeline.twin, "Z05", pipeline.cfg, reopenable=pipeline.engine.relief_edges))
    assert result.candidates_evaluated > singles
    assert result.candidates_evaluated <= singles + ic.pair_from_top * (ic.pair_from_top - 1) // 2


def test_the_sweep_is_within_the_interactive_budget(surge):
    """PRD §16: a ~20-candidate sweep over a 15-minute horizon in under 3 s."""
    _, pipeline = surge
    result = pipeline.interventions.recommend("Z05")
    assert result.sweep_ms < 3000, f"{result.candidates_evaluated} candidates took {result.sweep_ms} ms"


def test_the_sweep_leaves_the_live_venue_untouched(surge):
    """Twenty-odd candidates each reconfigure a twin. If any of that reached
    the live one, running the recommendation panel would itself be an
    intervention."""
    _, pipeline = surge
    before = pipeline.twin.venue.model_dump_json()
    occupancy_before = {z: dict(p) for z, p in pipeline.engine.state.occupancy.items()}

    pipeline.interventions.recommend("Z05")

    assert pipeline.twin.venue.model_dump_json() == before
    assert pipeline.engine.state.occupancy == occupancy_before


def test_recommendations_carry_the_curve_the_preview_overlays(surge):
    """PRD task 5.6: the counterfactual risk curve is drawn on the live chart
    before the operator approves anything."""
    _, pipeline = surge
    option = pipeline.interventions.recommend("Z05").options[0]
    trajectory = option.projected.trajectory
    assert trajectory
    assert [p.t_min_ahead for p in trajectory] == sorted(p.t_min_ahead for p in trajectory)
    assert trajectory[-1].t_min_ahead <= pipeline.cfg.simulation.horizon_minutes
    assert max(p.crs for p in trajectory) == pytest.approx(option.projected.peak_crs_zone)


def test_simulate_scores_an_arbitrary_action_set_against_doing_nothing(surge):
    _, pipeline = surge
    outcome = pipeline.interventions.simulate(
        "Z05", [action(pipeline.cfg, "ONE_WAY", "Z04->Z05", direction="rev")]
    )
    assert outcome.baseline.peak_crs_zone > outcome.projected.peak_crs_zone
    assert outcome.delta.peak_pressure_pct < 0
    assert outcome.horizon_min == pipeline.cfg.simulation.horizon_minutes


def test_a_useless_action_is_scored_as_useless(surge):
    """Metering the far-away South entry cannot reach the East Corridor inside
    a fifteen-minute horizon, and the engine should say so rather than dress
    it up."""
    _, pipeline = surge
    outcome = pipeline.interventions.simulate("Z05", [action(pipeline.cfg, "METER_GATE", "G2", rate_pps=2.5)])
    assert outcome.delta.peak_pressure_pct == pytest.approx(0.0, abs=1.0)
    assert outcome.score < 0.05


# ---------------------------------------------------------------------------
# Approval and fan-out (PRD §7.3, §7.4)
# ---------------------------------------------------------------------------


def test_approving_an_option_does_to_the_venue_what_was_predicted():
    """The Phase 5 exit gate. Three ranked actions at t≈21; approve the first;
    the twin reconfigures; the forecast bends down; the corridor comes back."""
    engine, pipeline = at_surge()
    result = pipeline.interventions.recommend("Z05")
    top = result.options[0]
    assert pipeline.alerts.active, "there should be a live alert to act on"

    intervention, _, _ = pipeline.interventions.apply("Z05", top.actions, approved_by="operator:test")

    closed_at = None
    while engine.state.t_min < 45:
        for event in pipeline.process_tick(engine.step()).alert_events:
            if event.kind == "closed" and closed_at is None:
                closed_at = engine.state.t_min

    assert closed_at is not None and closed_at < 25, "the alert should clear within minutes of the approval"
    assert not pipeline.alerts.active
    assert intervention.actual_peak_crs < intervention.baseline.peak_crs_zone / 3
    assert intervention.actual_peak_crs == pytest.approx(intervention.predicted.peak_crs_zone, abs=15.0)


def test_doing_nothing_leaves_the_corridor_in_a_crush():
    """The control for the test above — without it, "the alert closed" would
    be a property of the scenario rather than of the intervention."""
    engine, pipeline = at_surge()
    while engine.state.t_min < 45:
        pipeline.process_tick(engine.step())
    assert pipeline.store.latest["Z05"].crs > 70
    assert pipeline.alerts.active


def test_an_approved_action_is_not_undone_by_the_scenario_script():
    """`darshan-surge` pushes counterflow onto Z04->Z05 at t=24. Once an
    operator has made that passage one-way, the scripted "people push back"
    event is a consequence the intervention prevented, not a fact it has to
    survive — and replaying it would silently un-approve the action."""
    engine, pipeline = at_surge()
    one_way = action(pipeline.cfg, "ONE_WAY", "Z04->Z05", direction="rev")
    pipeline.interventions.apply("Z05", [one_way], approved_by="operator:test")

    while engine.state.t_min < 26:  # past the scripted counterflow event
        pipeline.process_tick(engine.step())

    assert pipeline.twin.edges["Z04->Z05"].state == "one_way_rev"
    assert pipeline.twin.edges["Z04->Z05"].counterflow_ratio == 0.0


def test_the_forecast_projects_the_venue_as_the_intervention_left_it():
    """An approval changes where people are directed, not just what is open.
    A forecast that re-synced gate state but not that routing would keep
    predicting a crush the evacuation route has already prevented — and hold
    the alert open over it."""
    engine, pipeline = at_surge()
    pipeline.interventions.apply(
        "Z05", [action(pipeline.cfg, "OPEN_EMERGENCY_EXIT", "E3")], approved_by="operator:test"
    )
    for _ in range(120):
        pipeline.process_tick(engine.step())

    forecast = pipeline.risk.forecast_for("Z05")
    assert forecast.peak_crs < 40, f"forecast still predicts {forecast.peak_crs:.0f} after the exit opened"


def test_approval_dispatches_a_task_broadcasts_and_writes_the_ledger():
    """PRD §7.4: one atomic decision, five consequences."""
    engine, pipeline = at_surge()
    occupancy = {z.zone_id: float(z.occupancy) for z in pipeline.store.latest.values()}
    actions = [action(pipeline.cfg, "OPEN_EMERGENCY_EXIT", "E3")]

    intervention, tasks, broadcast = pipeline.interventions.apply(
        "Z05", actions, approved_by="operator:test", note="rehearsal", occupancy=occupancy
    )

    assert pipeline.twin.gates["E3"].state == "open"  # 1. twin reconfigured
    assert len(tasks) == 1 and tasks[0].status == "issued"  # 2. task dispatched
    assert tasks[0].instruction and tasks[0].zone_id == "Z14"
    assert broadcast is not None and "Z05" in broadcast.zone_ids  # 3. broadcast composed
    assert broadcast.recipients_est > 0
    entry = pipeline.ledger.entries[-1]  # 4. ledger written
    assert entry.event_type == "intervention_applied" and entry.actor == "operator:test"
    assert entry.payload["intervention_id"] == intervention.id
    assert pipeline.ledger.verify() == (True, len(pipeline.ledger.entries))
    assert intervention.task_ids == [tasks[0].id]  # 5. record links it all together
    assert intervention.broadcast_id == broadcast.id


def test_a_broadcast_carries_one_language_and_says_so():
    """PRD §8.2's eight-language generation is Phase 6. Composing a fake
    multilingual payload now would be worse than an honest single-language
    one, so the record holds exactly what was actually generated."""
    _, pipeline = at_surge()
    _, _, broadcast = pipeline.interventions.apply(
        "Z05", [action(pipeline.cfg, "BROADCAST", "Z05")], approved_by="operator:test"
    )
    assert list(broadcast.languages) == ["en"]
    assert broadcast.languages["en"]


def test_the_predicted_outcome_is_recorded_before_the_twin_moves():
    """Otherwise "predicted vs actual" would compare the outcome against a
    projection taken from a venue that had already been fixed."""
    _, pipeline = at_surge()
    intervention, _, _ = pipeline.interventions.apply(
        "Z05", [action(pipeline.cfg, "ONE_WAY", "Z04->Z05", direction="rev")], approved_by="operator:test"
    )
    assert intervention.baseline.peak_crs_zone > 70
    assert intervention.predicted.peak_crs_zone < intervention.baseline.peak_crs_zone


def test_the_observed_curve_accumulates_on_the_predicted_curves_clock():
    """PRD §7.4's closing beat. Both series are minutes-since-approval, so the
    overlay is point for point rather than approximately aligned."""
    engine, pipeline = at_surge()
    intervention, _, _ = pipeline.interventions.apply(
        "Z05", [action(pipeline.cfg, "ONE_WAY", "Z04->Z05", direction="rev")], approved_by="operator:test"
    )
    while engine.state.t_min < 45:
        pipeline.process_tick(engine.step())

    horizon = pipeline.cfg.simulation.horizon_minutes
    times = [p.t_min_ahead for p in intervention.actual]
    assert times == sorted(times)
    assert times[0] > 0 and times[-1] <= horizon, "the actual curve stops at the horizon it was ranked over"
    step = pipeline.cfg.simulation.forecast_tick_seconds / 60.0
    assert times[1] - times[0] == pytest.approx(step, abs=1e-3)


def test_a_seek_rewinds_what_was_done_to_the_venue():
    """`/v1/sim/control` seek re-runs the scenario from zero. An approval that
    survived it would put the rehearsal in a state no live run can reach."""
    engine, pipeline = at_surge()
    pipeline.interventions.apply(
        "Z05", [action(pipeline.cfg, "OPEN_EMERGENCY_EXIT", "E3")], approved_by="operator:test"
    )
    assert pipeline.interventions.store.list()

    engine.reset()
    pipeline.reset()

    assert not pipeline.interventions.store.list()
    assert not pipeline.interventions.broadcasts
    assert not pipeline.tasks.list()
    assert pipeline.twin.gates["E3"].state == "closed"
    assert pipeline.twin.edges["Z05->Z14"].state == "closed"
    assert engine.inbound_fallbacks == {}
    assert engine.pinned == set()

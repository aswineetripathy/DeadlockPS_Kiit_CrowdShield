"""HTTP/WS surface added in Phase 2 (PRD §11.1, §11.2, §11.4) and Phase 3
(mesh/vision endpoints, tested here at the transport level — the sensing
logic itself is covered by test_mesh.py, test_worker.py and test_multimodal.py)."""

import json

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.config import Config
from app.main import app


@pytest.fixture(scope="module")
def client():
    """Seeking replays every tick through the full pipeline (see
    SimController.seek's docstring), and several tests here seek deep into a
    45-minute scenario — with the synthetic mesh/vision lanes on, that cost
    is Phase 3's sensing pipeline, not what this module is testing. Disabling
    `sensing.synthetic_lanes` for the app's config keeps this module fast and
    focused on the HTTP/WS surface; test_multimodal.py exercises the real
    server with sensing on."""
    fast_cfg = Config.load().model_copy(update={"sensing": Config.load().sensing.model_copy(update={"synthetic_lanes": False})})
    original_get_config = main_module.get_config
    main_module.get_config = lambda: fast_cfg
    try:
        with TestClient(app) as c:
            yield c
    finally:
        main_module.get_config = original_get_config


@pytest.fixture(scope="module")
def at_the_crush(client):
    """Scrub to just after the corridor alert opens. Seeking replays every
    tick through the pipeline, so this is the same state a live run reaches."""
    client.post("/v1/sim/control", json={"action": "reset"})
    client.post("/v1/sim/control", json={"action": "seek", "t_min": 24.0})
    return client


def test_state_is_scored(at_the_crush):
    zones = at_the_crush.get("/v1/state").json()
    z05 = next(z for z in zones if z["zone_id"] == "Z05")
    assert z05["crs"] > 0
    assert z05["pressure"] > 0
    assert sum(z05["drivers"].values()) == pytest.approx(1.0, abs=1e-6)


def test_zone_detail_carries_the_decomposition_and_sources(at_the_crush):
    """PRD §11.1: "zone detail incl. factor decomposition and source list"."""
    z05 = at_the_crush.get("/v1/zones/Z05").json()
    assert set(z05["drivers"]) == {"density", "pressure", "compression", "counterflow", "rate", "jostle"}
    assert z05["sources"] == ["sim"]


def test_history_window_is_measured_in_simulated_time(at_the_crush):
    five = at_the_crush.get("/v1/zones/Z05/history", params={"window": "5m"}).json()
    thirty = at_the_crush.get("/v1/zones/Z05/history", params={"window": "30m"}).json()
    assert len(five) == 150  # 5 min / 2 s tick
    assert len(thirty) > len(five)
    assert five[-1]["zone_id"] == "Z05"


def test_history_rejects_a_malformed_window(at_the_crush):
    assert at_the_crush.get("/v1/zones/Z05/history", params={"window": "soon"}).status_code == 422


def test_history_of_an_unknown_zone_is_404(at_the_crush):
    assert at_the_crush.get("/v1/zones/ZZZ/history").status_code == 404


def test_active_alerts_are_served(at_the_crush):
    alerts = at_the_crush.get("/v1/alerts", params={"active": True}).json()
    assert [a["zone_id"] for a in alerts] == ["Z05"]
    assert alerts[0]["state"] == "open"
    assert alerts[0]["ttc_min"] is not None


def test_an_alert_can_be_acknowledged_but_not_dismissed(at_the_crush):
    """Acknowledging records that an operator saw it. Only the risk actually
    falling closes an alert, so a live crush cannot be clicked off the board."""
    alert_id = at_the_crush.get("/v1/alerts").json()[0]["id"]
    assert at_the_crush.patch(f"/v1/alerts/{alert_id}", json={"state": "acknowledged"}).json()["state"] == "acknowledged"
    assert at_the_crush.patch(f"/v1/alerts/{alert_id}", json={"state": "closed"}).status_code == 422
    assert at_the_crush.get("/v1/alerts").json()[0]["state"] == "acknowledged"


def test_acknowledging_an_unknown_alert_is_404(at_the_crush):
    assert at_the_crush.patch("/v1/alerts/nope", json={"state": "acknowledged"}).status_code == 404


# -- Zone forecast (PRD §9.1 task 4.4) --------------------------------------
# Still on `at_the_crush`'s seek — these must run before any test below
# resets or re-seeks the shared, module-scoped client (that fixture's setup
# only runs once; see its docstring).


def test_zone_forecast_has_a_trajectory_once_the_venue_is_under_load(at_the_crush):
    forecast = at_the_crush.get("/v1/zones/Z05/forecast").json()
    assert forecast["zone_id"] == "Z05"
    assert forecast["trajectory"]
    t_values = [p["t_min_ahead"] for p in forecast["trajectory"]]
    assert t_values == sorted(t_values)


def test_zone_forecast_of_an_unknown_zone_is_404(client):
    assert client.get("/v1/zones/ZZZ/forecast").status_code == 404


# -- Audit ledger (PRD §11.5) ------------------------------------------------


def test_alert_lifecycle_is_written_to_the_audit_ledger(at_the_crush):
    entries = at_the_crush.get("/v1/audit").json()
    event_types = {e["event_type"] for e in entries}
    assert "alert_opened" in event_types
    z05_entries = [e for e in entries if e["payload"].get("zone_id") == "Z05"]
    assert z05_entries


def test_the_ledger_verifies_intact(at_the_crush):
    assert at_the_crush.get("/v1/audit/verify").json()["intact"] is True


def test_acknowledging_an_alert_is_also_audited(at_the_crush):
    alert_id = at_the_crush.get("/v1/alerts").json()[0]["id"]
    at_the_crush.patch(f"/v1/alerts/{alert_id}", json={"state": "acknowledged"})
    entries = at_the_crush.get("/v1/audit").json()
    assert any(e["event_type"] == "alert_acknowledged" for e in entries)


def test_observations_accept_the_extended_contract(client):
    """counterflow/throughflow are additive on Observation; a lane that sends
    them must not be rejected, and one that omits them must still work."""
    body = {
        "observations": [
            {"zone_id": "Z05", "source_id": "cam-east-corridor", "modality": "vision",
             "density": 3.1, "speed_var": 0.006, "divergence": -0.003,
             "counterflow": 0.4, "throughflow": 5.2, "confidence": 0.8},
            {"zone_id": "Z05", "source_id": "mesh", "modality": "mesh",
             "motion_mix": {"still": 0.3, "walking": 0.4, "jostling": 0.3}},
        ]
    }
    assert client.post("/v1/observations", json=body).json() == {"accepted": 2}


def test_observations_still_reject_anything_that_could_identify_a_person(client):
    """PRD §5.1: the schema is the enforcement, not a policy document."""
    body = {"observations": [{"zone_id": "Z05", "source_id": "mesh", "modality": "mesh", "lat": 20.29, "lng": 85.84}]}
    assert client.post("/v1/observations", json=body).status_code == 422


def test_a_new_stream_client_is_primed_with_the_current_picture(client):
    """A dashboard that connects mid-incident must see the open alert — and
    what to do about it — immediately, not on the next state change. The
    options are already computed and cached, so priming them costs nothing
    and saves the new client from asking for a sweep the server has run."""
    client.post("/v1/sim/control", json={"action": "reset"})
    client.post("/v1/sim/control", json={"action": "seek", "t_min": 24.0})
    with client.websocket_connect("/v1/stream") as ws:
        messages = [json.loads(ws.receive_text()) for _ in range(4)]
    kinds = [m["type"] for m in messages]
    assert kinds == ["tick", "alert", "recommendation", "sim"]
    assert messages[1]["alert"]["zone_id"] == "Z05"
    assert messages[1]["event"] == "opened"
    assert messages[2]["zone_id"] == "Z05" and messages[2]["options"]


def test_a_seek_reproduces_the_alert_history_exactly(client):
    """`/v1/sim/control` is a demo control, so scrubbing to a moment has to
    land on the state a live run reaches — including which alerts are open
    and when they opened."""
    opened = []
    for _ in range(2):
        client.post("/v1/sim/control", json={"action": "reset"})
        client.post("/v1/sim/control", json={"action": "seek", "t_min": 26.0})
        alerts = client.get("/v1/alerts").json()
        opened.append([(a["zone_id"], a["opened_at_sim_min"], a["crs"], a["basis"]) for a in alerts])
    assert opened[0] == opened[1]
    assert opened[0][0][0] == "Z05"


def test_reset_clears_alerts_and_state(client):
    client.post("/v1/sim/control", json={"action": "reset"})
    assert client.get("/v1/alerts").json() == []
    assert all(z["crs"] == 0 for z in client.get("/v1/state").json())


# -- Incidents (PRD §10.1, §11.3) -------------------------------------------
# Order-independent: zone_id is validated against the twin, not sim state, so
# these are safe to run after the reset above.


def test_an_incident_can_be_reported_and_listed(client):
    body = {"zone_id": "Z05", "category": "barricade", "reported_by_role": "citizen", "raw_text": "fence down"}
    created = client.post("/v1/incidents", json=body).json()
    assert created["status"] == "new"
    listed = client.get("/v1/incidents").json()
    assert any(i["id"] == created["id"] for i in listed)


def test_reporting_an_incident_in_an_unknown_zone_is_422(client):
    body = {"zone_id": "ZZZ", "category": "other"}
    assert client.post("/v1/incidents", json=body).status_code == 422


def test_an_incidents_status_can_be_updated(client):
    created = client.post("/v1/incidents", json={"zone_id": "Z05", "category": "medical"}).json()
    updated = client.patch(f"/v1/incidents/{created['id']}", json={"status": "acknowledged"})
    assert updated.json()["status"] == "acknowledged"


def test_updating_an_unknown_incident_is_404(client):
    assert client.patch("/v1/incidents/nope", json={"status": "resolved"}).status_code == 404


# -- Intervention engine, routing and tasks (PRD §7, §11.2) ------------------
#
# The engine's behaviour is covered by test_interventions.py and
# test_routing.py; what these check is the HTTP surface over it — validation,
# route ordering, the approval handshake and the WS fan-out.


@pytest.fixture
def alerting(client):
    """A fresh replay to just after the corridor alert opens. Function-scoped
    because approving an intervention reconfigures the venue, and a shared
    fixture would leak that into every later test in the module."""
    client.post("/v1/sim/control", json={"action": "reset"})
    client.post("/v1/sim/control", json={"action": "seek", "t_min": 22.0})
    return client


def test_recommendations_are_ranked_with_deltas_and_a_curve(alerting):
    body = alerting.get("/v1/interventions/recommend", params={"zone": "Z05"}).json()
    assert body["zone_id"] == "Z05"
    assert body["baseline"]["peak_crs_zone"] > 70
    assert body["options"], "an alerting corridor should have options"
    assert body["sweep_ms"] < 3000  # PRD §16

    first = body["options"][0]
    assert first["rank"] == 1
    assert first["actions"] and first["actions"][0]["label"]
    assert first["delta"]["peak_pressure_pct"] < 0
    assert first["projected"]["trajectory"], "the preview overlay needs the projected curve"
    assert first["rationale"]


def test_recommend_is_not_swallowed_by_the_intervention_id_route(alerting):
    """`/v1/interventions/recommend` and `/v1/interventions/{id}` overlap, so
    declaration order is load-bearing."""
    assert alerting.get("/v1/interventions/recommend", params={"zone": "Z05"}).status_code == 200
    assert alerting.get("/v1/interventions/nope").status_code == 404


def test_an_unknown_zone_is_404_in_the_query_and_422_in_a_body(client):
    """Matching the convention `/v1/observations` and `/v1/incidents` already
    set: a zone id that names the resource is a 404, a zone id that is one
    field of a malformed body is a 422."""
    assert client.get("/v1/interventions/recommend", params={"zone": "ZZZ"}).status_code == 404
    assert client.get("/v1/routes/safe", params={"from": "ZZZ"}).status_code == 404

    body = {"zone_id": "ZZZ", "actions": [{"type": "BROADCAST", "target": "Z05"}]}
    assert client.post("/v1/interventions/simulate", json=body).status_code == 422
    assert client.post("/v1/interventions/apply", json={**body, "approved_by": "op"}).status_code == 422


def test_simulate_scores_an_arbitrary_action_set(alerting):
    body = {
        "zone_id": "Z05",
        "actions": [{"type": "ONE_WAY", "target": "Z04->Z05", "params": {"direction": "rev"}}],
    }
    outcome = alerting.post("/v1/interventions/simulate", json=body).json()
    assert outcome["baseline"]["peak_crs_zone"] > outcome["projected"]["peak_crs_zone"]
    assert outcome["delta"]["peak_pressure_pct"] < 0


@pytest.mark.parametrize(
    "actions",
    [
        [],
        [{"type": "OPEN_GATE", "target": "G99"}],
        [{"type": "ONE_WAY", "target": "ZZZ->Z05", "params": {"direction": "rev"}}],
        [{"type": "ONE_WAY", "target": "Z04->Z05"}],  # missing direction
        [{"type": "METER_GATE", "target": "G3"}],  # missing rate
        [{"type": "DEPLOY_MARSHALS", "target": "ZZZ"}],
    ],
)
def test_an_action_naming_something_the_venue_does_not_have_is_422(client, actions):
    """A typo should be a 422 at the door, not a KeyError inside the CTM."""
    body = {"zone_id": "Z05", "actions": actions}
    assert client.post("/v1/interventions/simulate", json=body).status_code == 422


def test_approving_a_recommendation_reconfigures_the_venue_and_fans_out(alerting):
    """PRD §7.3 and §7.4 over HTTP: quote the option the engine offered, and
    one call produces the twin change, the task, the broadcast and the record."""
    offered = alerting.get("/v1/interventions/recommend", params={"zone": "Z05"}).json()
    option = offered["options"][0]

    applied = alerting.post(
        "/v1/interventions/apply",
        json={"zone_id": "Z05", "recommendation_id": option["id"], "approved_by": "operator:test"},
    ).json()

    assert applied["approved_by"] == "operator:test"
    assert [a["type"] for a in applied["actions"]] == [a["type"] for a in option["actions"]]
    assert applied["predicted"]["peak_crs_zone"] < applied["baseline"]["peak_crs_zone"]
    assert applied["task_ids"] and applied["broadcast_id"]

    assert any(i["id"] == applied["id"] for i in alerting.get("/v1/interventions").json())
    assert alerting.get(f"/v1/interventions/{applied['id']}").json()["id"] == applied["id"]
    assert alerting.get("/v1/tasks").json()[0]["id"] in applied["task_ids"]
    assert alerting.get("/v1/broadcasts").json()[0]["id"] == applied["broadcast_id"]

    audit = alerting.get("/v1/audit").json()
    assert audit[-1]["event_type"] == "intervention_applied"
    assert alerting.get("/v1/audit/verify").json() == {"intact": True, "entries": len(audit)}


def test_an_approval_without_a_named_human_is_rejected(alerting):
    """The absence of an autonomous execution path is a design position, not
    an oversight (PRD §7.3, §12.1) — the schema is where it is enforced."""
    body = {"zone_id": "Z05", "actions": [{"type": "BROADCAST", "target": "Z05"}]}
    assert alerting.post("/v1/interventions/apply", json=body).status_code == 422
    assert alerting.post("/v1/interventions/apply", json={**body, "approved_by": ""}).status_code == 422


def test_approving_an_option_the_engine_never_offered_is_rejected(alerting):
    alerting.get("/v1/interventions/recommend", params={"zone": "Z05"})
    body = {"zone_id": "Z05", "recommendation_id": "made-up", "approved_by": "operator:test"}
    assert alerting.post("/v1/interventions/apply", json=body).status_code == 404


def test_apply_needs_either_a_recommendation_or_actions(alerting):
    body = {"zone_id": "Z05", "approved_by": "operator:test"}
    assert alerting.post("/v1/interventions/apply", json=body).status_code == 422


def test_an_approval_reaches_connected_dashboards(alerting):
    """PRD §11.4's `action`, `task` and `broadcast` messages."""
    with alerting.websocket_connect("/v1/stream") as ws:
        while json.loads(ws.receive_text())["type"] != "sim":
            pass  # drain the priming burst, which ends with the sim status
        alerting.post(
            "/v1/interventions/apply",
            json={
                "zone_id": "Z05",
                "actions": [{"type": "OPEN_EMERGENCY_EXIT", "target": "E3"}],
                "approved_by": "operator:test",
            },
        )
        received = [json.loads(ws.receive_text()) for _ in range(4)]

    assert [m["type"] for m in received] == ["action", "task", "broadcast", "recommendation"]
    assert received[0]["action"]["approved_by"] == "operator:test"
    assert received[1]["event"] == "dispatched"
    assert received[2]["broadcast"]["zone_ids"][0] == "Z05"
    assert received[3]["zone_id"] == "Z05"


def test_a_marshal_can_be_dispatched_and_advance_the_task(client):
    task = client.post(
        "/v1/marshals/marshal-7/tasks",
        json={"zone_id": "Z05", "instruction": "Hold the north barricade", "urgency": "immediate"},
    ).json()
    assert task["marshal_id"] == "marshal-7"
    assert client.get("/v1/tasks", params={"marshal": "marshal-7"}).json()[0]["id"] == task["id"]

    assert client.patch(f"/v1/tasks/{task['id']}", json={"status": "en_route"}).json()["status"] == "en_route"
    assert client.patch(f"/v1/tasks/{task['id']}", json={"status": "accepted"}).status_code == 409
    assert client.patch("/v1/tasks/nope", json={"status": "accepted"}).status_code == 404


def test_dispatching_into_an_unknown_zone_is_422(client):
    body = {"zone_id": "ZZZ", "instruction": "go"}
    assert client.post("/v1/marshals/marshal-7/tasks", json=body).status_code == 422


def test_the_safe_route_endpoint_answers_with_both_routes(client):
    route = client.get("/v1/routes/safe", params={"from": "Z07", "to": "EXIT"}).json()
    assert route["safest"]["zones"][0] == "Z07"
    assert route["safest"]["zones"][-1] == "OUTSIDE"
    assert route["shortest"]["zones"]
    assert route["reason"]


def test_safe_route_validates_both_endpoints(client):
    assert client.get("/v1/routes/safe", params={"from": "ZZZ"}).status_code == 404
    assert client.get("/v1/routes/safe", params={"from": "Z07", "to": "ZZZ"}).status_code == 404


def test_a_venue_with_every_exit_shut_reports_no_route_rather_than_a_wrong_one(client):
    twin = main_module.state.twin
    original = {gid: g.state for gid, g in twin.gates.items()}
    for gate in twin.gates.values():
        gate.state = "closed"
    try:
        assert client.get("/v1/routes/safe", params={"from": "Z07", "to": "EXIT"}).status_code == 409
    finally:
        for gid, st in original.items():
            twin.gates[gid].state = st


# -- Audit window and the incident push (PRD §11.3, §11.4) ------------------


def test_the_audit_ledger_can_be_read_as_a_window(client):
    """PRD §11.3's `GET /v1/audit?from=&to=`. Wall-clock, not simulated time —
    an inquiry asks when an operator actually acted (see app/ledger.py)."""
    client.post("/v1/sim/control", json={"action": "reset"})
    client.post("/v1/sim/control", json={"action": "seek", "t_min": 24.0})
    entries = client.get("/v1/audit").json()
    assert entries, "seeking through the crush should have chained some alerts"

    cut = entries[-1]["ts"]
    assert [e["seq"] for e in client.get("/v1/audit", params={"from": cut}).json()] == [entries[-1]["seq"]]
    assert client.get("/v1/audit", params={"to": entries[0]["ts"]}).json()[0]["seq"] == entries[0]["seq"]
    assert client.get("/v1/audit", params={"from": "2099-01-01T00:00:00Z"}).json() == []
    # A naive datetime is read as UTC rather than 422'd.
    assert client.get("/v1/audit", params={"from": "2000-01-01T00:00:00"}).json() == entries


def test_a_filed_incident_reaches_connected_dashboards(client):
    """PRD §11.4's `incident` message. The report is pushed so a portal does
    not wait out a poll interval to show a citizen's report of the thing it
    is already alerting on."""
    with client.websocket_connect("/v1/stream") as ws:
        while json.loads(ws.receive_text())["type"] != "sim":
            pass  # drain the priming burst
        created = client.post("/v1/incidents", json={"zone_id": "Z05", "category": "barricade"}).json()
        pushed = json.loads(ws.receive_text())
        assert pushed["type"] == "incident"
        assert pushed["incident"]["id"] == created["id"]

        client.patch(f"/v1/incidents/{created['id']}", json={"status": "acknowledged"})
        assert json.loads(ws.receive_text())["incident"]["status"] == "acknowledged"


def test_scrubbing_to_a_live_alert_also_offers_its_interventions(client):
    """PRD §7.1 starts the engine "when a zone escalates to Orange or above".
    A seek lands on exactly that state, and `/v1/sim/control` is *the* demo
    control (§11.3) — arriving at the crush with an empty recommendations
    panel would make the headline feature look like it only works if you sit
    through the whole scenario."""
    client.post("/v1/sim/control", json={"action": "reset"})
    with client.websocket_connect("/v1/stream") as ws:
        while json.loads(ws.receive_text())["type"] != "sim":
            pass
        client.post("/v1/sim/control", json={"action": "seek", "t_min": 24.0})
        types = []
        for _ in range(6):
            msg = json.loads(ws.receive_text())
            types.append(msg["type"])
            if msg["type"] == "recommendation":
                assert msg["zone_id"] == "Z05"
                assert msg["options"], "an alerting corridor should arrive with options attached"
                assert msg["candidates_evaluated"] > 0
                break
        assert "recommendation" in types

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
    """A dashboard that connects mid-incident must see the open alert
    immediately, not on the next state change."""
    client.post("/v1/sim/control", json={"action": "reset"})
    client.post("/v1/sim/control", json={"action": "seek", "t_min": 24.0})
    with client.websocket_connect("/v1/stream") as ws:
        messages = [json.loads(ws.receive_text()) for _ in range(3)]
    kinds = [m["type"] for m in messages]
    assert kinds == ["tick", "alert", "sim"]
    assert messages[1]["alert"]["zone_id"] == "Z05"
    assert messages[1]["event"] == "opened"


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

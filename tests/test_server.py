"""Isolated tests for FOGBLOCK Flask HTTP endpoints, validation, and staleness."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from backend.server import create_app


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "test_fogblock.db"
    app = create_app(db_path=db_file, stale_seconds=1.0, api_token="")
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


@pytest.fixture()
def auth_client(tmp_path: Path):
    db_file = tmp_path / "test_fogblock_auth.db"
    app = create_app(db_path=db_file, stale_seconds=5.0, api_token="secret-token-123")
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True
    assert data["status"] == "OK"
    assert data["service"] == "FOGBLOCK"
    assert data["db_ok"] is True


def test_truck_post_and_data_get(client):
    sample_truck = {
        "type": "TRUCK_DATA",
        "node_id": 2771484813,
        "gps_fix": True,
        "latitude": 11.6643,
        "longitude": 78.1460,
        "speed_kmph": 35.5,
        "distance_cm": 120.0,
        "accel_x": 0.97,
        "accel_y": 0.20,
        "accel_z": 0.02,
        "gyro_x": 0.1,
        "gyro_y": 0.2,
        "gyro_z": 0.3,
        "roll": 2.5,
        "pitch": 1.5,
        "dynamic_accel_g": 0.1,
        "movement": "NORMAL",
        "status": "NORMAL",
    }
    post_resp = client.post("/truck", json=sample_truck)
    assert post_resp.status_code == 200
    assert post_resp.get_json()["ok"] is True

    get_resp = client.get("/data")
    assert get_resp.status_code == 200
    body = get_resp.get_json()
    assert "2771484813" in body["trucks"]
    truck = body["trucks"]["2771484813"]
    assert truck["gps_fix"] is True
    assert truck["latitude"] == pytest.approx(11.6643)
    assert truck["online"] is True
    assert truck["connection_status"] == "ONLINE"


def test_truck_no_gps_fix_does_not_invent_coordinates(client):
    sample_truck = {
        "type": "TRUCK_DATA",
        "node_id": "TRUCK_02",
        "gps_fix": False,
        "latitude": 0.0,
        "longitude": 0.0,
        "speed_kmph": 0.0,
        "distance_cm": 25.0,
        "status": "CRITICAL",
    }
    resp = client.post("/truck", json=sample_truck)
    assert resp.status_code == 200

    data = client.get("/data").get_json()
    truck = data["trucks"]["TRUCK_02"]
    assert truck["gps_fix"] is False
    assert truck["latitude"] is None
    assert truck["longitude"] is None
    assert any(a["category"] == "GPS_UNAVAILABLE" for a in data["alerts"])
    assert any(a["category"] == "OBSTACLE_CRITICAL" for a in data["alerts"])


def test_roadside_post_and_history(client):
    sample_roadside = {
        "type": "ROADSIDE_DATA",
        "node_id": 3748377481,
        "temperature_c": 29.8,
        "humidity_percent": 60.8,
        "light_raw": 207,
        "light_percent": 5,
        "dark": True,
        "white_led": True,
    }
    post_resp = client.post("/roadside", json=sample_roadside)
    assert post_resp.status_code == 200

    data = client.get("/data").get_json()
    node = data["roadside"]["3748377481"]
    assert node["temperature_c"] == pytest.approx(29.8)
    assert node["dark"] is True
    assert node["white_led"] is True
    assert node["online"] is True

    hist = client.get("/history/roadside?limit=10").get_json()
    assert len(hist["readings"]) == 1


def test_malformed_payloads_do_not_crash(client):
    # Non-JSON body
    r1 = client.post("/truck", data="not-json", content_type="text/plain")
    assert r1.status_code == 400
    assert r1.get_json()["ok"] is False

    # Missing node_id
    r2 = client.post("/truck", json={"type": "TRUCK_DATA"})
    assert r2.status_code == 400

    # Wrong type
    r3 = client.post("/roadside", json={"type": "TRUCK_DATA", "node_id": "1"})
    assert r3.status_code == 400

    # NaN / bad sensor fields should be safely nulled, not crash
    r4 = client.post("/roadside", json={"type": "ROADSIDE_DATA", "node_id": "R1", "temperature_c": "bad"})
    assert r4.status_code == 200


def test_staleness_marks_node_offline(client):
    client.post("/roadside", json={"type": "ROADSIDE_DATA", "node_id": "R_STALE", "temperature_c": 25.0})
    time.sleep(1.15)
    data = client.get("/data").get_json()
    node = data["roadside"]["R_STALE"]
    assert node["online"] is False
    assert node["connection_status"] == "OFFLINE"
    assert any(a["category"] == "COMM_FAILURE" for a in data["alerts"])


def test_api_token_auth(auth_client):
    # Health remains accessible
    assert auth_client.get("/health").status_code == 200

    # Missing token -> 401
    r_unauth = auth_client.post("/truck", json={"type": "TRUCK_DATA", "node_id": "T1"})
    assert r_unauth.status_code == 401

    # Valid X-API-Key -> 200
    r_ok = auth_client.post(
        "/truck",
        json={"type": "TRUCK_DATA", "node_id": "T1"},
        headers={"X-API-Key": "secret-token-123"},
    )
    assert r_ok.status_code == 200


def test_block_edit_events_and_alert_ack(client):
    # Create, edit, reserve, release a block and verify events endpoint
    c_resp = client.post(
        "/blocks",
        json={
            "block_id": "BLK-E1",
            "name": "Initial Name",
            "start_lat": 11.6640,
            "start_lon": 78.1455,
            "end_lat": 11.6644,
            "end_lon": 78.1458,
        },
    )
    assert c_resp.status_code == 201

    e_resp = client.put("/blocks/BLK-E1", json={"name": "Updated Name", "notes": "Fog zone"})
    assert e_resp.status_code == 200
    assert e_resp.get_json()["block"]["name"] == "Updated Name"

    client.post("/blocks/BLK-E1/reserve", json={"truck_id": "T-10"})
    client.post("/blocks/BLK-E1/release", json={"force": True})

    ev_resp = client.get("/blocks/events")
    assert ev_resp.status_code == 200
    actions = [ev["action"] for ev in ev_resp.get_json()["events"]]
    assert "RELEASE" in actions
    assert "RESERVE" in actions
    assert "EDIT" in actions

    # Trigger a persisted alert and acknowledge it
    client.post(
        "/truck",
        json={"type": "TRUCK_DATA", "node_id": "T-10", "gps_fix": False, "distance_cm": 20.0, "status": "CRITICAL"},
    )
    alerts = client.get("/alerts").get_json()["alerts"]
    assert len(alerts) >= 1
    aid = alerts[0]["id"]
    ack_resp = client.post(f"/alerts/{aid}/ack")
    assert ack_resp.status_code == 200
    assert ack_resp.get_json()["acknowledged"] is True

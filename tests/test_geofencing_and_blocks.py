"""Isolated tests for FOGBLOCK geofencing, polygon block occupancy, and web UI."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.app import create_app


@pytest.fixture()
def client(tmp_path: Path):
    app = create_app(db_path=tmp_path / "fogblock_geo.db", stale_seconds=10.0, api_token="")
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def test_web_ui_and_csv_export(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"FOGBLOCK" in resp.data

    csv_resp = client.get("/export/truck.csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.content_type


def test_geofence_crud_and_violations(client):
    poly = [
        [11.6640, 78.1455],
        [11.6640, 78.1465],
        [11.6650, 78.1465],
        [11.6650, 78.1455],
    ]
    create_resp = client.post(
        "/geofences",
        json={
            "name": "North Pit Restricted",
            "zone_type": "Restricted Zone",
            "severity": "CRITICAL",
            "polygon": poly,
        },
    )
    assert create_resp.status_code == 201
    gf_id = create_resp.get_json()["geofence"]["id"]

    # Truck with gps_fix: false must NOT trigger geofence violation
    no_fix = client.post(
        "/truck",
        json={"node_id": "T-1", "gps_fix": False, "latitude": 11.6645, "longitude": 78.1460},
    )
    assert no_fix.status_code == 200
    assert no_fix.get_json()["geofence_events"] == []

    # Truck enters Restricted Zone -> RESTRICTED_ZONE_ENTRY
    enter_resp = client.post(
        "/truck",
        json={"node_id": "T-1", "gps_fix": True, "latitude": 11.6645, "longitude": 78.1460, "speed_kmph": 20.0},
    )
    assert enter_resp.status_code == 200
    evs = enter_resp.get_json()["geofence_events"]
    assert any(e["event_type"] == "RESTRICTED_ZONE_ENTRY" for e in evs)

    # Same packet inside -> no duplicate GEOFENCE_VIOLATION
    stay_resp = client.post(
        "/truck",
        json={"node_id": "T-1", "gps_fix": True, "latitude": 11.6646, "longitude": 78.1461, "speed_kmph": 20.0},
    )
    assert stay_resp.get_json()["geofence_events"] == []

    # Truck exits -> GEOFENCE_EXIT
    exit_resp = client.post(
        "/truck",
        json={"node_id": "T-1", "gps_fix": True, "latitude": 11.6680, "longitude": 78.1490, "speed_kmph": 20.0},
    )
    assert any(e["event_type"] == "GEOFENCE_EXIT" for e in exit_resp.get_json()["geofence_events"])

    # Update & Delete geofence
    upd = client.put(f"/geofences/{gf_id}", json={"zone_type": "Speed-Limit Zone", "speed_limit_kmph": 15.0})
    assert upd.status_code == 200
    assert upd.get_json()["geofence"]["speed_limit_kmph"] == 15.0

    speed_viol = client.post(
        "/truck",
        json={"node_id": "T-1", "gps_fix": True, "latitude": 11.6645, "longitude": 78.1460, "speed_kmph": 32.0},
    )
    assert any(e["event_type"] == "SPEED_LIMIT_EXCEEDED" for e in speed_viol.get_json()["geofence_events"])

    del_resp = client.delete(f"/geofences/{gf_id}")
    assert del_resp.status_code == 200


def test_automatic_polygon_block_occupancy_and_release(client):
    b01_poly = [
        [11.6600, 78.1400],
        [11.6600, 78.1410],
        [11.6610, 78.1410],
        [11.6610, 78.1400],
    ]
    b02_poly = [
        [11.6620, 78.1400],
        [11.6620, 78.1410],
        [11.6630, 78.1410],
        [11.6630, 78.1400],
    ]
    client.post("/blocks", json={"block_id": "B01", "name": "Seg 1", "polygon": b01_poly, "status": "FREE"})
    client.post("/blocks", json={"block_id": "B02", "name": "Seg 2", "polygon": b02_poly, "status": "FREE"})

    # Truck enters B01
    r1 = client.post("/truck", json={"node_id": "TRK-9", "gps_fix": True, "latitude": 11.6605, "longitude": 78.1405})
    assert r1.get_json()["current_block_id"] == "B01"

    blocks = {b["block_id"]: b for b in client.get("/blocks").get_json()["blocks"]}
    assert blocks["B01"]["status"] == "OCCUPIED"
    assert blocks["B01"]["occupied_by"] == "TRK-9"
    assert blocks["B02"]["status"] == "FREE"

    # Truck moves to B02 -> B01 auto-released to FREE, B02 becomes OCCUPIED
    r2 = client.post("/truck", json={"node_id": "TRK-9", "gps_fix": True, "latitude": 11.6625, "longitude": 78.1405})
    assert r2.get_json()["current_block_id"] == "B02"

    blocks2 = {b["block_id"]: b for b in client.get("/blocks").get_json()["blocks"]}
    assert blocks2["B01"]["status"] == "FREE"
    assert blocks2["B01"]["occupied_by"] is None
    assert blocks2["B02"]["status"] == "OCCUPIED"
    assert blocks2["B02"]["occupied_by"] == "TRK-9"


def test_roadside_location_endpoint(client):
    resp = client.post(
        "/roadside/location",
        json={"node_id": "RS-1", "name": "Pit Gate", "latitude": 11.6641, "longitude": 78.1459},
    )
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True


def test_map_uses_osm_and_no_carto():
    map_js = Path("frontend/static/js/map.js").read_text(encoding="utf-8")
    assert "tile.openstreetmap.org" in map_js
    assert "carto.com" not in map_js.lower()
    assert "cartocdn" not in map_js.lower()


def test_circular_geofences_and_demo_mode_isolation(client):
    # Real truck 1809814668 sends real reading
    client.post(
        "/truck",
        json={"node_id": 1809814668, "gps_fix": True, "latitude": 11.6643, "longitude": 78.1460, "speed_kmph": 15.0},
    )

    # Create circular Restricted Zone & Exit Boundary
    c1 = client.post(
        "/geofences",
        json={
            "name": "Demo Pit Circle",
            "zone_type": "Restricted Zone",
            "severity": "CRITICAL",
            "shape_type": "circle",
            "center_lat": 11.6655,
            "center_lon": 78.1472,
            "radius_m": 50.0,
        },
    )
    assert c1.status_code == 201

    c2 = client.post(
        "/geofences",
        json={
            "name": "Main Safe Boundary",
            "zone_type": "Exit Boundary",
            "severity": "WARNING",
            "shape_type": "circle",
            "center_lat": 11.6643,
            "center_lon": 78.1460,
            "radius_m": 200.0,
        },
    )
    assert c2.status_code == 201

    # Demo truck enters Demo Pit Circle -> CRITICAL RESTRICTED_ZONE_ENTRY with data_source=DEMO
    m1 = client.post("/demo/move", json={"latitude": 11.6655, "longitude": 78.1472, "speed_kmph": 20.0})
    assert m1.status_code == 200
    evs1 = m1.get_json()["geofence_events"]
    assert any(e["event_type"] == "RESTRICTED_ZONE_ENTRY" and e["data_source"] == "DEMO" for e in evs1)

    # Demo truck loses GPS -> GPS_LOST_GEOFENCE once
    m_lost = client.post("/demo/move", json={"gps_fix": False})
    assert any(e["event_type"] == "GPS_LOST_GEOFENCE" for e in m_lost.get_json()["geofence_events"])

    # Real truck history must still contain ONLY the 1 real ESP32 reading (demo never overwrote it)
    hist = client.get("/history/truck?limit=20").get_json()["readings"]
    assert len(hist) == 1
    assert hist[0]["node_id"] == "1809814668"

    # Reset demo
    r_reset = client.post("/demo/reset", json={})
    assert r_reset.status_code == 200
    assert r_reset.get_json()["demo"]["truck"]["status"] == "NORMAL"


def test_boundary_point_hysteresis_and_gps_recovery(tmp_path: Path):
    from backend.database import DatabaseManager
    from backend.geofencing import GeofenceManager, point_in_polygon

    poly = [
        [11.6640, 78.1450],
        [11.6640, 78.1460],
        [11.6650, 78.1460],
        [11.6650, 78.1450],
    ]
    # Point directly on polygon edge & vertex must be inside
    assert point_in_polygon(11.6640, 78.1455, poly) is True
    assert point_in_polygon(11.6640, 78.1450, poly) is True

    db = DatabaseManager(db_path=tmp_path / "hysteresis.db")
    gm = GeofenceManager(db=db, hysteresis_m=3.0, gps_loss_timeout_s=0.0)
    gm.create_geofence("Slope Zone", "Warning Zone", "WARNING", polygon=poly)

    # Enter zone
    evs1 = gm.evaluate_truck({"node_id": "1809814668", "gps_fix": True, "latitude": 11.6645, "longitude": 78.1455})
    assert any(e["event_type"] == "GEOFENCE_ENTER" for e in evs1)

    # Small 1m fluctuation just outside 11.6640 (~0.00001 deg = 1.1m) -> hysteresis keeps truck inside (no exit)
    evs2 = gm.evaluate_truck({"node_id": "1809814668", "gps_fix": True, "latitude": 11.66399, "longitude": 78.1455})
    assert evs2 == []

    # Move > 5m outside (~0.00006 deg = 6.6m) -> triggers GEOFENCE_EXIT
    evs3 = gm.evaluate_truck({"node_id": "1809814668", "gps_fix": True, "latitude": 11.66394, "longitude": 78.1455})
    assert any(e["event_type"] == "GEOFENCE_EXIT" for e in evs3)

    # GPS loss -> triggers GPS_LOST_GEOFENCE once, preserves last valid GPS
    evs_lost1 = gm.evaluate_truck({"node_id": "1809814668", "gps_fix": False})
    assert any(e["event_type"] == "GPS_LOST_GEOFENCE" for e in evs_lost1)
    evs_lost2 = gm.evaluate_truck({"node_id": "1809814668", "gps_fix": False})
    assert evs_lost2 == []
    last_gps = gm.get_last_valid_gps("1809814668")
    assert last_gps is not None and last_gps["latitude"] == pytest.approx(11.66394)

    # GPS recovery -> triggers GPS_RECOVERED and resumes monitoring
    evs_rec = gm.evaluate_truck({"node_id": "1809814668", "gps_fix": True, "latitude": 11.6645, "longitude": 78.1455})
    assert any(e["event_type"] == "GPS_RECOVERED" for e in evs_rec)
    assert any(e["event_type"] == "GEOFENCE_ENTER" for e in evs_rec)


def test_restart_persistence_and_duplicate_demo_zones(tmp_path: Path):
    db_file = tmp_path / "restart.db"
    app1 = create_app(db_path=db_file, stale_seconds=10.0, api_token="")
    with app1.test_client() as c1:
        # Duplicate demo zones prevention
        r1 = c1.post("/demo/zones", json={})
        assert r1.status_code == 200
        assert len(r1.get_json()["created"]) == 4

        r2 = c1.post("/demo/zones", json={})
        assert r2.status_code == 200
        assert len(r2.get_json()["created"]) == 0
        assert len(r2.get_json()["skipped"]) == 4

        # Real truck enters Demo Restricted Zone before restart
        t1 = c1.post("/truck", json={"node_id": 1809814668, "gps_fix": True, "latitude": 11.6655, "longitude": 78.1472})
        assert any(e["event_type"] == "RESTRICTED_ZONE_ENTRY" for e in t1.get_json()["geofence_events"])

    # Simulate application restart on the same SQLite DB
    app2 = create_app(db_path=db_file, stale_seconds=10.0, api_token="")
    with app2.test_client() as c2:
        t2 = c2.post("/truck", json={"node_id": 1809814668, "gps_fix": True, "latitude": 11.6655, "longitude": 78.1472})
        # Must NOT emit duplicate RESTRICTED_ZONE_ENTRY after restart
        assert t2.get_json()["geofence_events"] == []


def test_hardware_documentation_and_svg_diagrams(client):
    import xml.etree.ElementTree as ET

    index_resp = client.get("/")
    assert index_resp.status_code == 200
    assert b"Hardware Documentation" in index_resp.data

    diagrams = (
        "truck-node-circuit.svg",
        "roadside-node-circuit.svg",
        "power-distribution.svg",
        "system-architecture.svg",
    )
    for name in diagrams:
        resp = client.get(f"/docs/hardware/diagrams/{name}")
        assert resp.status_code == 200
        assert b"<svg" in resp.data
        ET.fromstring(resp.data.decode("utf-8"))

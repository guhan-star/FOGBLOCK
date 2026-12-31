"""Flask + Socket.IO real-time backend server for FOGBLOCK Smart Mine Haul Road Safety."""

from __future__ import annotations

import csv
import hmac
import io
import logging
import time
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from flask import Flask, Response, jsonify, render_template, request, send_from_directory
from flask_socketio import SocketIO

from backend.alert_manager import AlertManager
from backend.block_manager import BlockError, BlockManager
from backend.config import Config
from backend.data_processor import DataProcessor, ValidationError, utc_now_iso
from backend.database import DatabaseManager
from backend.geofencing import GeofenceError, GeofenceManager
from backend.models import is_valid_gps_coord

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("fogblock.app")

ROOT_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = ROOT_DIR / "frontend" / "templates"
STATIC_DIR = ROOT_DIR / "frontend" / "static"

socketio = SocketIO(cors_allowed_origins="*", async_mode="threading")


def create_app(
    db_path: Path | str | None = None,
    stale_seconds: float | None = None,
    api_token: str | None = None,
) -> Flask:
    """Create and configure the FOGBLOCK Flask + Socket.IO application."""
    app = Flask(
        __name__,
        template_folder=str(TEMPLATE_DIR),
        static_folder=str(STATIC_DIR),
    )
    start_epoch = time.time()

    db = DatabaseManager(db_path=db_path)
    processor = DataProcessor(stale_seconds=stale_seconds)
    block_manager = BlockManager(db=db)
    geofence_manager = GeofenceManager(db=db)
    alert_manager = AlertManager(db=db)
    configured_token = (Config.API_TOKEN if api_token is None else api_token).strip()

    # Isolated Demo Mode state (never overwrites real ESP32 truck_readings)
    demo_state: dict[str, Any] = {
        "active": False,
        "running": False,
        "scenario": "idle",
        "step_index": 0,
        "truck": {
            "node_id": "DEMO-TRUCK-01",
            "is_demo": True,
            "online": True,
            "gps_fix": True,
            "latitude": 11.6643,
            "longitude": 78.1460,
            "speed_kmph": 22.0,
            "satellites": 9,
            "status": "NORMAL",
            "received_at": utc_now_iso(),
            "trail": [[11.6643, 78.1460]],
        },
    }

    app.extensions["fogblock_db"] = db
    app.extensions["fogblock_processor"] = processor
    app.extensions["fogblock_blocks"] = block_manager
    app.extensions["fogblock_geofences"] = geofence_manager
    app.extensions["fogblock_alerts"] = alert_manager
    app.extensions["fogblock_demo"] = demo_state

    socketio.init_app(app)

    def require_auth(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if not configured_token:
                return fn(*args, **kwargs)
            provided = request.headers.get("X-API-Key", "").strip()
            if not provided:
                auth_header = request.headers.get("Authorization", "")
                if auth_header.lower().startswith("bearer "):
                    provided = auth_header[7:].strip()
            if not provided or not hmac.compare_digest(provided, configured_token):
                return jsonify({"ok": False, "error": "Unauthorized: invalid or missing API token."}), 401
            return fn(*args, **kwargs)

        return wrapper

    def _parse_json_body() -> dict[str, Any]:
        payload = request.get_json(silent=True)
        if payload is None:
            raise ValidationError("Request body must be valid JSON with Content-Type: application/json.")
        if not isinstance(payload, dict):
            raise ValidationError("JSON body must be an object.")
        return payload

    def _build_snapshot() -> dict[str, Any]:
        trucks = processor.get_latest_trucks()
        roadside = processor.get_latest_roadside()
        roadside_locs = db.get_roadside_locations()
        for nid, loc in roadside_locs.items():
            if nid in roadside:
                roadside[nid]["latitude"] = loc["latitude"]
                roadside[nid]["longitude"] = loc["longitude"]
                roadside[nid]["name"] = loc["name"]

        blocks = block_manager.list_blocks()
        block_summary = block_manager.get_summary()
        geofences = geofence_manager.list_geofences()
        live_alerts = alert_manager.evaluate_live_system(trucks, roadside)

        # Build real truck movement trails from SQLite history (valid GPS only)
        truck_trails: dict[str, list[list[float]]] = {}
        for nid, t_rec in trucks.items():
            hist = db.get_recent_truck_readings(limit=40, node_id=nid)
            pts = [
                [float(r["latitude"]), float(r["longitude"])]
                for r in reversed(hist)
                if r.get("gps_fix") and is_valid_gps_coord(r.get("latitude"), r.get("longitude"))
            ]
            truck_trails[nid] = pts
            if not t_rec.get("gps_fix"):
                last_valid = geofence_manager.get_last_valid_gps(nid)
                if last_valid:
                    t_rec["last_valid_gps"] = last_valid

        return {
            "ok": True,
            "server_time": utc_now_iso(),
            "stale_threshold_seconds": processor.stale_seconds,
            "trucks": trucks,
            "truck_trails": truck_trails,
            "roadside": roadside,
            "roadside_locations": roadside_locs,
            "blocks": blocks,
            "block_summary": block_summary,
            "geofences": geofences,
            "geofence_inside": geofence_manager.get_inside_map(),
            "alerts": live_alerts,
            "alert_history": db.get_recent_alerts(limit=50),
            "geofence_events": geofence_manager.get_events(limit=50),
            "demo": demo_state,
        }

    def _emit_snapshot(extra_events: list[dict[str, Any]] | None = None) -> None:
        try:
            snap = _build_snapshot()
            socketio.emit("telemetry_update", snap)
            if extra_events:
                socketio.emit("alert_event", {"events": extra_events})
        except Exception as exc:
            logger.debug("Socket.IO emit skipped: %s", exc)

    @app.errorhandler(ValidationError)
    def handle_validation_error(err: ValidationError):
        return jsonify({"ok": False, "error": str(err)}), 400

    @app.errorhandler(BlockError)
    def handle_block_error(err: BlockError):
        return jsonify({"ok": False, "error": str(err)}), err.status_code

    @app.errorhandler(GeofenceError)
    def handle_geofence_error(err: GeofenceError):
        return jsonify({"ok": False, "error": str(err)}), err.status_code

    @app.errorhandler(404)
    def handle_not_found(_err: Any):
        return jsonify({"ok": False, "error": "Endpoint not found."}), 404

    @app.errorhandler(405)
    def handle_method_not_allowed(_err: Any):
        return jsonify({"ok": False, "error": "HTTP method not allowed."}), 405

    @app.errorhandler(Exception)
    def handle_unexpected_error(err: Exception):
        logger.exception("Unhandled server error: %s", err)
        return jsonify({"ok": False, "error": "Internal server error."}), 500

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/docs/hardware/diagrams/<path:filename>")
    def serve_hardware_diagram(filename: str):
        diagrams_dir = ROOT_DIR / "docs" / "hardware" / "diagrams"
        return send_from_directory(str(diagrams_dir), filename)

    @app.get("/health")
    def health():
        trucks = processor.get_latest_trucks()
        roadside = processor.get_latest_roadside()
        db_ok = db.health_check()
        return (
            jsonify(
                {
                    "ok": db_ok,
                    "status": "OK" if db_ok else "DEGRADED",
                    "service": "FOGBLOCK",
                    "timestamp": utc_now_iso(),
                    "uptime_seconds": round(time.time() - start_epoch, 2),
                    "db_ok": db_ok,
                    "auth_enabled": bool(configured_token),
                    "stale_threshold_seconds": processor.stale_seconds,
                    "active_trucks": sum(1 for t in trucks.values() if t["online"]),
                    "total_trucks_seen": len(trucks),
                    "active_roadside": sum(1 for r in roadside.values() if r["online"]),
                    "total_roadside_seen": len(roadside),
                }
            ),
            200 if db_ok else 503,
        )

    @app.post("/truck")
    @require_auth
    def ingest_truck():
        payload = _parse_json_body()
        normalized = processor.process_truck_payload(payload)

        block_alerts: list[dict[str, Any]] = []
        geofence_events: list[dict[str, Any]] = []
        current_block_id: str | None = None

        if normalized["gps_fix"] and is_valid_gps_coord(normalized["latitude"], normalized["longitude"]):
            lat = float(normalized["latitude"])
            lon = float(normalized["longitude"])
            current_block_id, block_alerts = block_manager.update_truck_block_occupancy(
                normalized["node_id"], lat, lon
            )
            normalized["current_block_id"] = current_block_id
            processor.set_truck_current_block(normalized["node_id"], current_block_id)

        geofence_events = geofence_manager.evaluate_truck(normalized, data_source="REAL")

        reading_id = db.insert_truck_reading(normalized)
        truck_alerts = alert_manager.evaluate_truck(normalized, persist=True)
        alert_manager.record_external_alerts(block_alerts, persist=True)

        logger.info(
            "TRUCK node=%s status=%s gps_fix=%s block=%s",
            normalized["node_id"],
            normalized["status"],
            normalized["gps_fix"],
            current_block_id,
        )
        _emit_snapshot(extra_events=geofence_events + block_alerts)

        return (
            jsonify(
                {
                    "ok": True,
                    "reading_id": reading_id,
                    "node_id": normalized["node_id"],
                    "received_at": normalized["received_at"],
                    "status": normalized["status"],
                    "current_block_id": current_block_id,
                    "alerts_triggered": len(truck_alerts) + len(block_alerts),
                    "geofence_events": geofence_events,
                }
            ),
            200,
        )

    @app.post("/roadside")
    @require_auth
    def ingest_roadside():
        payload = _parse_json_body()
        normalized = processor.process_roadside_payload(payload)
        reading_id = db.insert_roadside_reading(normalized)
        alerts = alert_manager.evaluate_roadside(normalized, persist=True)
        logger.info(
            "ROADSIDE node=%s temp=%sC hum=%s%% dark=%s white_led=%s",
            normalized["node_id"],
            normalized["temperature_c"],
            normalized["humidity_percent"],
            normalized["dark"],
            normalized["white_led"],
        )
        _emit_snapshot()
        return (
            jsonify(
                {
                    "ok": True,
                    "reading_id": reading_id,
                    "node_id": normalized["node_id"],
                    "received_at": normalized["received_at"],
                    "alerts_triggered": len(alerts),
                }
            ),
            200,
        )

    @app.post("/roadside/location")
    @require_auth
    def set_roadside_location():
        body = _parse_json_body()
        node_id = str(body.get("node_id", "")).strip()
        if not node_id:
            raise ValidationError("node_id is required.")
        try:
            lat = float(body["latitude"])
            lon = float(body["longitude"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValidationError("Valid latitude and longitude are required.") from exc
        if not is_valid_gps_coord(lat, lon):
            raise ValidationError("Invalid GPS coordinates.")
        name = str(body.get("name", f"Roadside {node_id}")).strip()
        db.set_roadside_location(node_id, name, lat, lon, utc_now_iso())
        _emit_snapshot()
        return jsonify({"ok": True, "node_id": node_id, "latitude": lat, "longitude": lon}), 200

    @app.get("/data")
    @require_auth
    def get_combined_data():
        return jsonify(_build_snapshot()), 200

    @app.get("/history/truck")
    @require_auth
    def history_truck():
        node_id = request.args.get("node_id")
        try:
            limit = int(request.args.get("limit", 100))
        except ValueError:
            limit = 100
        return jsonify({"ok": True, "readings": db.get_recent_truck_readings(limit=limit, node_id=node_id)}), 200

    @app.get("/history/roadside")
    @require_auth
    def history_roadside():
        node_id = request.args.get("node_id")
        try:
            limit = int(request.args.get("limit", 100))
        except ValueError:
            limit = 100
        return jsonify({"ok": True, "readings": db.get_recent_roadside_readings(limit=limit, node_id=node_id)}), 200

    @app.get("/alerts")
    @require_auth
    def get_alerts():
        try:
            limit = int(request.args.get("limit", 100))
        except ValueError:
            limit = 100
        trucks = processor.get_latest_trucks()
        roadside = processor.get_latest_roadside()
        return (
            jsonify(
                {
                    "ok": True,
                    "active_alerts": alert_manager.evaluate_live_system(trucks, roadside),
                    "alerts": db.get_recent_alerts(limit=limit),
                }
            ),
            200,
        )

    @app.post("/alerts/<int:alert_id>/acknowledge")
    @app.post("/alerts/<int:alert_id>/ack")
    @require_auth
    def acknowledge_alert(alert_id: int):
        updated = db.acknowledge_alert(alert_id, utc_now_iso())
        if not updated:
            return jsonify({"ok": False, "error": f"Alert {alert_id} not found."}), 404
        _emit_snapshot()
        return jsonify({"ok": True, "alert_id": alert_id, "acknowledged": True}), 200

    @app.get("/blocks")
    @require_auth
    def list_blocks():
        return jsonify({"ok": True, "blocks": block_manager.list_blocks(), "summary": block_manager.get_summary()}), 200

    @app.get("/blocks/events")
    @require_auth
    def list_block_events():
        try:
            limit = int(request.args.get("limit", 200))
        except ValueError:
            limit = 200
        return jsonify({"ok": True, "events": db.get_block_events(limit=limit)}), 200

    @app.post("/blocks")
    @require_auth
    def create_or_update_block():
        body = _parse_json_body()
        if "block_id" not in body:
            raise ValidationError("Missing required field: block_id")
        block, created = block_manager.upsert_block(body)
        _emit_snapshot()
        return jsonify({"ok": True, "block": block}), 201 if created else 200

    @app.put("/blocks/<block_id>")
    @require_auth
    def edit_block(block_id: str):
        body = _parse_json_body()
        block = block_manager.edit_block(
            block_id=block_id,
            name=body.get("name"),
            start_lat=body.get("start_lat"),
            start_lon=body.get("start_lon"),
            end_lat=body.get("end_lat"),
            end_lon=body.get("end_lon"),
            polygon=body.get("polygon"),
            length_m=body.get("length_m"),
            notes=body.get("notes"),
        )
        if body.get("status"):
            block = block_manager.set_block_status(block_id, body["status"], notes=body.get("notes"))
        _emit_snapshot()
        return jsonify({"ok": True, "block": block}), 200

    @app.post("/blocks/<block_id>/reserve")
    @require_auth
    def reserve_block(block_id: str):
        body = _parse_json_body()
        block = block_manager.reserve_block(block_id=block_id, truck_id=body.get("truck_id"))
        _emit_snapshot()
        return jsonify({"ok": True, "block": block}), 200

    @app.post("/blocks/<block_id>/occupy")
    @require_auth
    def occupy_block(block_id: str):
        body = _parse_json_body()
        block = block_manager.occupy_block(block_id=block_id, truck_id=body.get("truck_id"))
        _emit_snapshot()
        return jsonify({"ok": True, "block": block}), 200

    @app.post("/blocks/<block_id>/release")
    @require_auth
    def release_block(block_id: str):
        body = request.get_json(silent=True) or {}
        block = block_manager.release_block(
            block_id=block_id,
            truck_id=body.get("truck_id"),
            force=bool(body.get("force", False)),
        )
        _emit_snapshot()
        return jsonify({"ok": True, "block": block}), 200

    @app.patch("/blocks/<block_id>/status")
    @require_auth
    def update_block_status(block_id: str):
        body = _parse_json_body()
        block = block_manager.set_block_status(
            block_id=block_id,
            status=body.get("status", ""),
            notes=body.get("notes"),
        )
        _emit_snapshot()
        return jsonify({"ok": True, "block": block}), 200

    @app.delete("/blocks/<block_id>")
    @require_auth
    def delete_block(block_id: str):
        block_manager.delete_block(block_id)
        _emit_snapshot()
        return jsonify({"ok": True, "deleted": block_id}), 200

    @app.get("/geofences")
    @require_auth
    def list_geofences():
        return jsonify({"ok": True, "geofences": geofence_manager.list_geofences()}), 200

    @app.post("/geofences")
    @require_auth
    def create_geofence():
        body = _parse_json_body()
        gf = geofence_manager.create_geofence(
            name=body.get("name", ""),
            zone_type=body.get("zone_type", "Safe Zone"),
            severity=body.get("severity", "WARNING"),
            polygon=body.get("polygon"),
            shape_type=body.get("shape_type", "polygon"),
            center_lat=body.get("center_lat"),
            center_lon=body.get("center_lon"),
            radius_m=body.get("radius_m"),
            speed_limit_kmph=body.get("speed_limit_kmph"),
            active=bool(body.get("active", True)),
        )
        _emit_snapshot()
        return jsonify({"ok": True, "geofence": gf}), 201

    @app.put("/geofences/<int:geofence_id>")
    @require_auth
    def update_geofence(geofence_id: int):
        body = _parse_json_body()
        gf = geofence_manager.update_geofence(
            geofence_id=geofence_id,
            name=body.get("name"),
            zone_type=body.get("zone_type"),
            severity=body.get("severity"),
            polygon=body.get("polygon"),
            shape_type=body.get("shape_type"),
            center_lat=body.get("center_lat"),
            center_lon=body.get("center_lon"),
            radius_m=body.get("radius_m"),
            speed_limit_kmph=body.get("speed_limit_kmph"),
            active=body.get("active"),
        )
        _emit_snapshot()
        return jsonify({"ok": True, "geofence": gf}), 200

    # ---------------- DEMO MODE ENDPOINTS (Isolated from Real ESP32 Data) ----------------

    @app.get("/demo/status")
    @require_auth
    def demo_status():
        return jsonify({"ok": True, "demo": demo_state}), 200

    @app.post("/demo/mode")
    @require_auth
    def demo_mode_toggle():
        body = _parse_json_body()
        demo_state["active"] = bool(body.get("active", False))
        if not demo_state["active"]:
            demo_state["running"] = False
        _emit_snapshot()
        return jsonify({"ok": True, "demo": demo_state}), 200

    @app.post("/demo/move")
    @require_auth
    def demo_move():
        body = _parse_json_body()
        demo_state["active"] = True
        dt = demo_state["truck"]
        gps_fix = bool(body.get("gps_fix", True))
        dt["gps_fix"] = gps_fix
        dt["received_at"] = utc_now_iso()

        if gps_fix:
            try:
                lat = float(body["latitude"])
                lon = float(body["longitude"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValidationError("Valid latitude and longitude are required.") from exc
            if not is_valid_gps_coord(lat, lon):
                raise ValidationError("Invalid GPS coordinates.")
            dt["latitude"] = lat
            dt["longitude"] = lon
            dt["speed_kmph"] = float(body.get("speed_kmph", dt["speed_kmph"]))
            dt["trail"].append([lat, lon])
            if len(dt["trail"]) > 50:
                dt["trail"] = dt["trail"][-50:]
        else:
            dt["latitude"] = None
            dt["longitude"] = None

        events = geofence_manager.evaluate_truck(dt, data_source="DEMO")
        if any(e["severity"] == "CRITICAL" for e in events):
            dt["status"] = "CRITICAL"
        elif any(e["severity"] == "WARNING" for e in events):
            dt["status"] = "WARNING"
        elif events:
            dt["status"] = "NORMAL"

        _emit_snapshot(extra_events=events)
        return jsonify({"ok": True, "demo": demo_state, "geofence_events": events}), 200

    @app.post("/demo/reset")
    @require_auth
    def demo_reset():
        body = request.get_json(silent=True) or {}
        lat = float(body.get("latitude", 11.6643))
        lon = float(body.get("longitude", 78.1460))
        demo_state["running"] = False
        demo_state["scenario"] = "idle"
        demo_state["step_index"] = 0
        demo_state["truck"].update(
            {
                "gps_fix": True,
                "latitude": lat,
                "longitude": lon,
                "speed_kmph": 22.0,
                "status": "NORMAL",
                "received_at": utc_now_iso(),
                "trail": [[lat, lon]],
            }
        )
        geofence_manager.reset_truck_state("DEMO-TRUCK-01")
        _emit_snapshot()
        return jsonify({"ok": True, "demo": demo_state}), 200

    @app.post("/demo/zones")
    @require_auth
    def create_demo_zones():
        """Idempotently create the 4 demonstration geofence zones without duplicates."""
        existing_names = {g["name"].strip().lower() for g in geofence_manager.list_geofences()}
        templates = [
            {"name": "Demo Safe Zone", "zone_type": "Safe Zone", "severity": "INFO", "shape_type": "circle", "center_lat": 11.6643, "center_lon": 78.1460, "radius_m": 60.0},
            {"name": "Demo Warning Zone", "zone_type": "Warning Zone", "severity": "WARNING", "shape_type": "circle", "center_lat": 11.6649, "center_lon": 78.1466, "radius_m": 45.0},
            {"name": "Demo Restricted Zone", "zone_type": "Restricted Zone", "severity": "CRITICAL", "shape_type": "circle", "center_lat": 11.6655, "center_lon": 78.1472, "radius_m": 45.0},
            {"name": "Demo Exit Boundary", "zone_type": "Exit Boundary", "severity": "WARNING", "shape_type": "circle", "center_lat": 11.6648, "center_lon": 78.1465, "radius_m": 220.0},
        ]
        created: list[dict[str, Any]] = []
        skipped: list[str] = []
        for tpl in templates:
            if tpl["name"].lower() in existing_names:
                skipped.append(tpl["name"])
            else:
                created.append(geofence_manager.create_geofence(**tpl))
        if created:
            _emit_snapshot()
        return jsonify({"ok": True, "created": created, "skipped": skipped}), 200

    @app.delete("/geofences/<int:geofence_id>")
    @require_auth
    def delete_geofence(geofence_id: int):
        geofence_manager.delete_geofence(geofence_id)
        _emit_snapshot()
        return jsonify({"ok": True, "deleted": geofence_id}), 200

    @app.get("/geofences/events")
    @require_auth
    def list_geofence_events():
        try:
            limit = int(request.args.get("limit", 100))
        except ValueError:
            limit = 100
        return jsonify({"ok": True, "events": geofence_manager.get_events(limit=limit)}), 200

    @app.get("/export/<dataset>.csv")
    @require_auth
    def export_csv(dataset: str):
        rows: list[dict[str, Any]]
        if dataset == "truck":
            rows = db.get_recent_truck_readings(limit=1000)
        elif dataset == "roadside":
            rows = db.get_recent_roadside_readings(limit=1000)
        elif dataset == "alerts":
            rows = db.get_recent_alerts(limit=500)
        elif dataset == "blocks":
            rows = db.get_block_events(limit=500)
        elif dataset == "geofences":
            rows = geofence_manager.get_events(limit=500)
        else:
            return jsonify({"ok": False, "error": f"Unknown dataset '{dataset}'."}), 404

        output = io.StringIO()
        if rows:
            writer = csv.DictWriter(output, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        else:
            output.write("empty\n")

        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename=fogblock_{dataset}.csv"},
        )

    return app


def main() -> None:
    app = create_app()
    logger.info(
        "Starting FOGBLOCK Real-Time Server on %s:%s (LAN: http://%s:%s)",
        Config.HOST,
        Config.PORT,
        Config.LAN_IP,
        Config.PORT,
    )
    socketio.run(app, host=Config.HOST, port=Config.PORT, allow_unsafe_werkzeug=True)


if __name__ == "__main__":
    main()

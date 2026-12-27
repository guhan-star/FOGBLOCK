"""Thread-safe sensor payload validation, normalization, and live state store."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any

from backend.config import Config
from backend.models import (
    compute_truck_safety_statuses,
    is_valid_gps_coord,
    safe_bool,
    safe_float,
    safe_int,
)


class ValidationError(ValueError):
    """Raised when an incoming telemetry payload is structurally invalid."""


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_str(value: Any, default: str = "UNKNOWN", max_len: int = 64) -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text[:max_len] if text else default


class DataProcessor:
    """Validates incoming ESP32 JSON payloads and maintains latest live readings."""

    def __init__(self, stale_seconds: float | None = None) -> None:
        self.stale_seconds = float(stale_seconds) if stale_seconds is not None else Config.STALE_SECONDS
        self._lock = threading.RLock()
        self._latest_trucks: dict[str, dict[str, Any]] = {}
        self._latest_roadside: dict[str, dict[str, Any]] = {}

    def process_truck_payload(self, payload: Any) -> dict[str, Any]:
        """Validate, normalize, and store a Truck Node JSON payload."""
        if not isinstance(payload, dict):
            raise ValidationError("Payload must be a JSON object.")

        msg_type = _safe_str(payload.get("type"), default="")
        if msg_type and msg_type.upper() != "TRUCK_DATA":
            raise ValidationError(f"Expected type 'TRUCK_DATA', got '{msg_type}'.")

        raw_node_id = payload.get("node_id")
        if raw_node_id is None or str(raw_node_id).strip() == "":
            raise ValidationError("Missing required field 'node_id'.")
        node_id = str(raw_node_id).strip()[:64]

        now_epoch = time.time()
        now_iso = utc_now_iso()

        gps_fix = bool(safe_bool(payload.get("gps_fix"), default=False))
        lat = safe_float(payload.get("latitude"))
        lon = safe_float(payload.get("longitude"))

        if not gps_fix or not is_valid_gps_coord(lat, lon):
            gps_fix = False
            lat = None
            lon = None

        distance_cm = safe_float(payload.get("distance_cm"))
        if distance_cm is not None and distance_cm < 0:
            distance_cm = None

        speed_kmph = safe_float(payload.get("speed_kmph"))
        if speed_kmph is not None and speed_kmph < 0:
            speed_kmph = 0.0

        normalized: dict[str, Any] = {
            "type": "TRUCK_DATA",
            "node_id": node_id,
            "message_number": safe_int(payload.get("message_number")),
            "received_at": now_iso,
            "received_epoch": now_epoch,
            "gps_fix": gps_fix,
            "latitude": lat,
            "longitude": lon,
            "gps_age_ms": safe_int(payload.get("gps_age_ms")),
            "satellites": safe_int(payload.get("satellites")),
            "speed_kmph": speed_kmph,
            "mpu_available": safe_bool(payload.get("mpu_available"), default=None),
            "distance_cm": distance_cm,
            "accel_x": safe_float(payload.get("accel_x")),
            "accel_y": safe_float(payload.get("accel_y")),
            "accel_z": safe_float(payload.get("accel_z")),
            "gyro_x": safe_float(payload.get("gyro_x")),
            "gyro_y": safe_float(payload.get("gyro_y")),
            "gyro_z": safe_float(payload.get("gyro_z")),
            "roll": safe_float(payload.get("roll")),
            "pitch": safe_float(payload.get("pitch")),
            "dynamic_accel_g": safe_float(payload.get("dynamic_accel_g")),
            "tilt_warning": bool(safe_bool(payload.get("tilt_warning"), default=False)),
            "tilt_critical": bool(safe_bool(payload.get("tilt_critical"), default=False)),
            "obstacle_warning": bool(safe_bool(payload.get("obstacle_warning"), default=False)),
            "obstacle_critical": bool(safe_bool(payload.get("obstacle_critical"), default=False)),
            "current_block_id": None,
            "movement": _safe_str(payload.get("movement"), default="NORMAL").upper(),
            "raw_payload": payload,
        }

        tilt_st, obs_st, overall_st = compute_truck_safety_statuses(normalized)
        normalized["tilt_status"] = tilt_st
        normalized["obstacle_status"] = obs_st
        # Prefer explicit ESP32 status if provided, otherwise use computed safety status
        explicit_status = _safe_str(payload.get("status"), default="").upper()
        normalized["status"] = explicit_status if explicit_status else overall_st

        with self._lock:
            self._latest_trucks[node_id] = normalized

        return normalized

    def set_truck_current_block(self, node_id: str, block_id: str | None) -> None:
        with self._lock:
            if node_id in self._latest_trucks:
                self._latest_trucks[node_id]["current_block_id"] = block_id

    def process_roadside_payload(self, payload: Any) -> dict[str, Any]:
        """Validate, normalize, and store a Roadside Node JSON payload."""
        if not isinstance(payload, dict):
            raise ValidationError("Payload must be a JSON object.")

        msg_type = _safe_str(payload.get("type"), default="")
        if msg_type and msg_type.upper() != "ROADSIDE_DATA":
            raise ValidationError(f"Expected type 'ROADSIDE_DATA', got '{msg_type}'.")

        raw_node_id = payload.get("node_id")
        if raw_node_id is None or str(raw_node_id).strip() == "":
            raise ValidationError("Missing required field 'node_id'.")
        node_id = str(raw_node_id).strip()[:64]

        now_epoch = time.time()
        now_iso = utc_now_iso()

        temp_c = safe_float(payload.get("temperature_c"))
        if temp_c is not None and not (-50.0 <= temp_c <= 100.0):
            temp_c = None

        humidity = safe_float(payload.get("humidity_percent"))
        if humidity is not None and not (0.0 <= humidity <= 100.0):
            humidity = None

        light_raw = safe_int(payload.get("light_raw"))
        light_percent = safe_float(payload.get("light_percent"))
        if light_percent is not None:
            light_percent = max(0.0, min(100.0, light_percent))

        normalized: dict[str, Any] = {
            "type": "ROADSIDE_DATA",
            "node_id": node_id,
            "received_at": now_iso,
            "received_epoch": now_epoch,
            "temperature_c": temp_c,
            "humidity_percent": humidity,
            "light_raw": light_raw,
            "light_percent": light_percent,
            "dark": safe_bool(payload.get("dark"), default=None),
            "white_led": safe_bool(payload.get("white_led"), default=None),
            "raw_payload": payload,
        }

        with self._lock:
            self._latest_roadside[node_id] = normalized

        return normalized

    def _with_liveness(self, record: dict[str, Any], now_epoch: float) -> dict[str, Any]:
        copy = {k: v for k, v in record.items() if k != "raw_payload"}
        age = max(0.0, now_epoch - float(copy["received_epoch"]))
        is_online = age <= self.stale_seconds
        copy["age_seconds"] = round(age, 2)
        copy["online"] = is_online
        copy["connection_status"] = "ONLINE" if is_online else "OFFLINE"
        return copy

    def get_latest_trucks(self) -> dict[str, dict[str, Any]]:
        now_epoch = time.time()
        with self._lock:
            return {
                node_id: self._with_liveness(rec, now_epoch)
                for node_id, rec in self._latest_trucks.items()
            }

    def get_latest_roadside(self) -> dict[str, dict[str, Any]]:
        now_epoch = time.time()
        with self._lock:
            return {
                node_id: self._with_liveness(rec, now_epoch)
                for node_id, rec in self._latest_roadside.items()
            }

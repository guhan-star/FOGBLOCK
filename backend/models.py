"""Domain models, constants, and safety-logic helpers for FOGBLOCK."""

from __future__ import annotations

import math
from typing import Any

GEOFENCE_TYPES: tuple[str, ...] = (
    "Safe Zone",
    "Warning Zone",
    "Restricted Zone",
    "Exit Boundary",
    "Dangerous Slope Zone",
    "No-Entry Zone",
    "Speed-Limit Zone",
    "Loading Zone",
    "Unloading Zone",
    "Parking Zone",
    "General Safety Zone",
)

GEOFENCE_SEVERITIES: tuple[str, ...] = ("CRITICAL", "WARNING", "INFO")

BLOCK_STATUSES: tuple[str, ...] = (
    "FREE",
    "OCCUPIED",
    "RESTRICTED",
    "AVAILABLE",
    "RESERVED",
    "WARNING",
    "BLOCKED",
)

# Truck safety thresholds (matching ESP32 Truck Node firmware)
TILT_WARNING_DEG = 15.0
TILT_CRITICAL_DEG = 30.0
OBSTACLE_WARNING_CM = 100.0
OBSTACLE_CRITICAL_CM = 50.0


def safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def safe_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def safe_bool(value: Any, default: bool | None = None) -> bool | None:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(value)
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in {"true", "1", "yes", "on"}:
            return True
        if norm in {"false", "0", "no", "off"}:
            return False
    return default


def is_valid_gps_coord(lat: float | None, lon: float | None) -> bool:
    """Return True if coordinates are valid Earth bounds and not (0, 0)."""
    if lat is None or lon is None:
        return False
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return False
    if abs(lat) < 1e-6 and abs(lon) < 1e-6:
        return False
    return True


def compute_truck_safety_statuses(data: dict[str, Any]) -> tuple[str, str, str]:
    """Compute (tilt_status, obstacle_status, overall_safety_status) from ESP32 telemetry."""
    roll = safe_float(data.get("roll"))
    pitch = safe_float(data.get("pitch"))
    tilt_warn_flag = bool(safe_bool(data.get("tilt_warning"), False))
    tilt_crit_flag = bool(safe_bool(data.get("tilt_critical"), False))

    max_tilt = max(
        abs(roll) if roll is not None else 0.0,
        abs(pitch) if pitch is not None else 0.0,
    )

    if tilt_crit_flag or max_tilt >= TILT_CRITICAL_DEG:
        tilt_status = "CRITICAL"
    elif tilt_warn_flag or max_tilt >= TILT_WARNING_DEG:
        tilt_status = "WARNING"
    else:
        tilt_status = "NORMAL"

    dist = safe_float(data.get("distance_cm"))
    obs_warn_flag = bool(safe_bool(data.get("obstacle_warning"), False))
    obs_crit_flag = bool(safe_bool(data.get("obstacle_critical"), False))

    if obs_crit_flag or (dist is not None and 0 <= dist <= OBSTACLE_CRITICAL_CM):
        obstacle_status = "CRITICAL"
    elif obs_warn_flag or (dist is not None and 0 <= dist <= OBSTACLE_WARNING_CM):
        obstacle_status = "WARNING"
    elif dist is None or dist < 0:
        obstacle_status = "UNAVAILABLE"
    else:
        obstacle_status = "NORMAL"

    if "CRITICAL" in (tilt_status, obstacle_status):
        overall = "CRITICAL"
    elif "WARNING" in (tilt_status, obstacle_status):
        overall = "WARNING"
    else:
        overall = "NORMAL"

    return tilt_status, obstacle_status, overall

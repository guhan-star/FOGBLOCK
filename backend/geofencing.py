"""Geographic polygon & circular GPS Geofencing engine for FOGBLOCK.

Includes:
- Consistent boundary-on-edge point-in-polygon detection
- Configurable exit hysteresis (prevents GPS jitter flapping)
- GPS loss & recovery detection with stale last-known coordinate preservation
- SQLite-persisted truck geofence state across server restarts
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from typing import Any

from backend.data_processor import utc_now_iso
from backend.database import DatabaseManager
from backend.models import GEOFENCE_SEVERITIES, GEOFENCE_TYPES, is_valid_gps_coord


class GeofenceError(ValueError):
    status_code: int = 400


class GeofenceNotFoundError(GeofenceError):
    status_code = 404


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in metres between two WGS84 points."""
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _point_on_segment(
    lat: float,
    lon: float,
    a_lat: float,
    a_lon: float,
    b_lat: float,
    b_lon: float,
    eps: float = 1e-9,
) -> bool:
    """Return True if (lat, lon) lies directly on segment (a -> b) within tolerance."""
    cross = (lat - a_lat) * (b_lon - a_lon) - (lon - a_lon) * (b_lat - a_lat)
    if abs(cross) > eps * max(1.0, abs(b_lat - a_lat) + abs(b_lon - a_lon)):
        return False
    if min(a_lat, b_lat) - eps <= lat <= max(a_lat, b_lat) + eps:
        if min(a_lon, b_lon) - eps <= lon <= max(a_lon, b_lon) + eps:
            return True
    return False


def point_in_polygon(lat: float, lon: float, polygon: list[list[float]]) -> bool:
    """Ray-casting point-in-polygon check; points on edges/vertices count as inside."""
    n = len(polygon)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        yi, xi = float(polygon[i][0]), float(polygon[i][1])
        yj, xj = float(polygon[j][0]), float(polygon[j][1])
        if _point_on_segment(lat, lon, yi, xi, yj, xj):
            return True
        intersect = ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) if abs(yj - yi) > 1e-12 else 1e-12) + xi
        )
        if intersect:
            inside = not inside
        j = i
    return inside


def _point_to_segment_distance_m(
    lat: float,
    lon: float,
    a_lat: float,
    a_lon: float,
    b_lat: float,
    b_lon: float,
) -> float:
    """Approximate minimum distance in metres from (lat, lon) to segment AB."""
    cos_lat = max(0.1, math.cos(math.radians((a_lat + b_lat) / 2.0)))
    ax, ay = a_lon * 111320.0 * cos_lat, a_lat * 110540.0
    bx, by = b_lon * 111320.0 * cos_lat, b_lat * 110540.0
    px, py = lon * 111320.0 * cos_lat, lat * 110540.0

    dx, dy = bx - ax, by - ay
    len_sq = dx * dx + dy * dy
    if len_sq < 1e-9:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len_sq))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def distance_to_polygon_m(lat: float, lon: float, polygon: list[list[float]]) -> float:
    """Return 0.0 if inside/on polygon, else minimum distance in metres to its edges."""
    if not polygon:
        return float("inf")
    if point_in_polygon(lat, lon, polygon):
        return 0.0
    min_d = float("inf")
    n = len(polygon)
    for i in range(n):
        a_lat, a_lon = float(polygon[i][0]), float(polygon[i][1])
        b_lat, b_lon = float(polygon[(i + 1) % n][0]), float(polygon[(i + 1) % n][1])
        d = _point_to_segment_distance_m(lat, lon, a_lat, a_lon, b_lat, b_lon)
        if d < min_d:
            min_d = d
    return min_d


def distance_to_geofence_m(lat: float, lon: float, gf: dict[str, Any]) -> float:
    """Return 0.0 if inside/on geofence, else distance in metres outside its boundary."""
    shape = gf.get("shape_type", "polygon")
    if shape == "circle":
        clat = gf.get("center_lat")
        clon = gf.get("center_lon")
        rad = gf.get("radius_m")
        if clat is None or clon is None or rad is None:
            return float("inf")
        dist = haversine_m(lat, lon, float(clat), float(clon))
        return max(0.0, dist - float(rad))
    return distance_to_polygon_m(lat, lon, gf.get("polygon") or [])


def segment_to_corridor_polygon(
    start_lat: float,
    start_lon: float,
    end_lat: float,
    end_lon: float,
    half_width_m: float = 8.0,
) -> list[list[float]]:
    d_lat = end_lat - start_lat
    d_lon = end_lon - start_lon
    cos_lat = max(0.1, math.cos(math.radians((start_lat + end_lat) / 2.0)))
    dx = d_lon * 111320.0 * cos_lat
    dy = d_lat * 110540.0
    length = math.hypot(dx, dy)
    if length < 1e-3:
        dlat_box = half_width_m / 110540.0
        dlon_box = half_width_m / (111320.0 * cos_lat)
        return [
            [start_lat - dlat_box, start_lon - dlon_box],
            [start_lat - dlat_box, start_lon + dlon_box],
            [start_lat + dlat_box, start_lon + dlon_box],
            [start_lat + dlat_box, start_lon - dlon_box],
        ]
    nx = -dy / length
    ny = dx / length
    off_lon = (nx * half_width_m) / (111320.0 * cos_lat)
    off_lat = (ny * half_width_m) / 110540.0
    return [
        [round(start_lat + off_lat, 7), round(start_lon + off_lon, 7)],
        [round(end_lat + off_lat, 7), round(end_lon + off_lon, 7)],
        [round(end_lat - off_lat, 7), round(end_lon - off_lon, 7)],
        [round(start_lat - off_lat, 7), round(start_lon - off_lon, 7)],
    ]


def validate_polygon(polygon: Any) -> list[list[float]]:
    if not isinstance(polygon, list) or len(polygon) < 3:
        raise GeofenceError("Polygon must be a list of at least 3 [lat, lon] points.")
    cleaned: list[list[float]] = []
    for pt in polygon:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            raise GeofenceError("Each polygon vertex must be [lat, lon].")
        try:
            lat = float(pt[0])
            lon = float(pt[1])
        except (TypeError, ValueError) as exc:
            raise GeofenceError("Polygon coordinates must be numeric.") from exc
        if not is_valid_gps_coord(lat, lon):
            raise GeofenceError("Polygon contains invalid or zero GPS coordinates.")
        cleaned.append([lat, lon])
    return cleaned


def point_in_geofence(lat: float, lon: float, gf: dict[str, Any]) -> bool:
    """Check whether (lat, lon) is inside or on the boundary of a polygon or circle."""
    shape = gf.get("shape_type", "polygon")
    if shape == "circle":
        clat = gf.get("center_lat")
        clon = gf.get("center_lon")
        rad = gf.get("radius_m")
        if clat is None or clon is None or rad is None:
            return False
        return haversine_m(lat, lon, float(clat), float(clon)) <= float(rad)
    return point_in_polygon(lat, lon, gf.get("polygon") or [])


class GeofenceManager:
    """Manages persistent polygon & circular geofences with hysteresis and restart recovery."""

    def __init__(
        self,
        db: DatabaseManager,
        speed_cooldown_s: float = 20.0,
        hysteresis_m: float | None = None,
        gps_loss_timeout_s: float | None = None,
    ) -> None:
        self.db = db
        self.speed_cooldown_s = speed_cooldown_s
        self.hysteresis_m = (
            float(os.environ.get("FOGBLOCK_GEOFENCE_HYSTERESIS_M", "3.0"))
            if hysteresis_m is None
            else float(hysteresis_m)
        )
        self.gps_loss_timeout_s = (
            float(os.environ.get("FOGBLOCK_GPS_LOSS_TIMEOUT_S", "0.0"))
            if gps_loss_timeout_s is None
            else float(gps_loss_timeout_s)
        )
        self._lock = threading.RLock()
        self._truck_inside: dict[str, set[int]] = {}
        self._truck_had_gps: set[str] = set()
        self._truck_gps_lost_alerted: set[str] = set()
        self._truck_last_valid_gps: dict[str, dict[str, Any]] = {}
        self._last_speed_alert: dict[tuple[str, int], float] = {}
        self._load_persisted_state()

    def _load_persisted_state(self) -> None:
        """Restore truck geofence containment & GPS state from SQLite after restart."""
        try:
            with self.db.transaction() as conn:
                rows = conn.execute(
                    """
                    SELECT truck_id, inside_json, had_gps, gps_lost_alerted,
                           last_valid_lat, last_valid_lon, last_valid_at
                    FROM truck_geofence_state
                    """
                ).fetchall()
            for r in rows:
                tid = r["truck_id"]
                self._truck_inside[tid] = set(int(x) for x in json.loads(r["inside_json"] or "[]"))
                if r["had_gps"]:
                    self._truck_had_gps.add(tid)
                if r["gps_lost_alerted"]:
                    self._truck_gps_lost_alerted.add(tid)
                if r["last_valid_lat"] is not None and r["last_valid_lon"] is not None:
                    self._truck_last_valid_gps[tid] = {
                        "latitude": float(r["last_valid_lat"]),
                        "longitude": float(r["last_valid_lon"]),
                        "received_at": r["last_valid_at"],
                        "epoch": time.time(),
                    }
        except Exception:
            pass

    def _save_persisted_state(self, truck_id: str) -> None:
        inside_list = sorted(list(self._truck_inside.get(truck_id, set())))
        had_gps = 1 if truck_id in self._truck_had_gps else 0
        lost_alerted = 1 if truck_id in self._truck_gps_lost_alerted else 0
        last_gps = self._truck_last_valid_gps.get(truck_id) or {}
        now_iso = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO truck_geofence_state (
                    truck_id, inside_json, had_gps, gps_lost_alerted,
                    last_valid_lat, last_valid_lon, last_valid_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(truck_id) DO UPDATE SET
                    inside_json = excluded.inside_json,
                    had_gps = excluded.had_gps,
                    gps_lost_alerted = excluded.gps_lost_alerted,
                    last_valid_lat = excluded.last_valid_lat,
                    last_valid_lon = excluded.last_valid_lon,
                    last_valid_at = excluded.last_valid_at,
                    updated_at = excluded.updated_at
                """,
                (
                    truck_id,
                    json.dumps(inside_list),
                    had_gps,
                    lost_alerted,
                    last_gps.get("latitude"),
                    last_gps.get("longitude"),
                    last_gps.get("received_at"),
                    now_iso,
                ),
            )

    def create_geofence(
        self,
        name: str,
        zone_type: str,
        severity: str,
        polygon: list[list[float]] | None = None,
        shape_type: str = "polygon",
        center_lat: float | None = None,
        center_lon: float | None = None,
        radius_m: float | None = None,
        speed_limit_kmph: float | None = None,
        active: bool = True,
    ) -> dict[str, Any]:
        clean_name = str(name or "").strip()
        if not clean_name:
            raise GeofenceError("Geofence name is required.")
        if zone_type not in GEOFENCE_TYPES:
            raise GeofenceError(f"Invalid zone_type '{zone_type}'. Must be one of {GEOFENCE_TYPES}.")
        sev = str(severity or "WARNING").strip().upper()
        if sev not in GEOFENCE_SEVERITIES:
            raise GeofenceError(f"Invalid severity '{sev}'. Must be one of {GEOFENCE_SEVERITIES}.")

        shape = str(shape_type or "polygon").strip().lower()
        if shape not in ("polygon", "circle"):
            raise GeofenceError("shape_type must be 'polygon' or 'circle'.")

        clean_poly: list[list[float]] = []
        c_lat = c_lon = rad = None

        if shape == "circle":
            try:
                c_lat = float(center_lat)
                c_lon = float(center_lon)
                rad = float(radius_m)
            except (TypeError, ValueError) as exc:
                raise GeofenceError("Circular geofence requires numeric center_lat, center_lon, and radius_m.") from exc
            if not is_valid_gps_coord(c_lat, c_lon):
                raise GeofenceError("Circular geofence center coordinates are invalid.")
            if rad <= 0:
                raise GeofenceError("Circular geofence radius_m must be positive.")
        else:
            clean_poly = validate_polygon(polygon)

        spd_limit = None
        if zone_type == "Speed-Limit Zone":
            if speed_limit_kmph is None or float(speed_limit_kmph) <= 0:
                raise GeofenceError("Speed-Limit Zone requires a positive speed_limit_kmph.")
            spd_limit = float(speed_limit_kmph)
        elif speed_limit_kmph is not None:
            spd_limit = float(speed_limit_kmph)

        now_iso = utc_now_iso()
        with self._lock:
            with self.db.transaction() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO geofences (
                        name, zone_type, severity, shape_type, center_lat, center_lon,
                        radius_m, speed_limit_kmph, polygon_json, active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        clean_name, zone_type, sev, shape, c_lat, c_lon,
                        rad, spd_limit, json.dumps(clean_poly), 1 if active else 0, now_iso, now_iso,
                    ),
                )
                gid = int(cursor.lastrowid)
        return self.get_geofence(gid)

    @staticmethod
    def _row_to_dict(r: Any) -> dict[str, Any]:
        item = dict(r)
        item["polygon"] = json.loads(item.pop("polygon_json") or "[]")
        item["active"] = bool(item["active"])
        item["shape_type"] = item.get("shape_type") or "polygon"
        return item

    def list_geofences(self) -> list[dict[str, Any]]:
        with self._lock:
            with self.db.transaction() as conn:
                rows = conn.execute(
                    """
                    SELECT id, name, zone_type, severity, shape_type, center_lat, center_lon,
                           radius_m, speed_limit_kmph, polygon_json, active, created_at, updated_at
                    FROM geofences
                    ORDER BY id DESC
                    """
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_geofence(self, geofence_id: int) -> dict[str, Any]:
        with self._lock:
            with self.db.transaction() as conn:
                row = conn.execute(
                    """
                    SELECT id, name, zone_type, severity, shape_type, center_lat, center_lon,
                           radius_m, speed_limit_kmph, polygon_json, active, created_at, updated_at
                    FROM geofences WHERE id = ?
                    """,
                    (int(geofence_id),),
                ).fetchone()
        if row is None:
            raise GeofenceNotFoundError(f"Geofence {geofence_id} not found.")
        return self._row_to_dict(row)

    def update_geofence(
        self,
        geofence_id: int,
        name: str | None = None,
        zone_type: str | None = None,
        severity: str | None = None,
        polygon: list[list[float]] | None = None,
        shape_type: str | None = None,
        center_lat: float | None = None,
        center_lon: float | None = None,
        radius_m: float | None = None,
        speed_limit_kmph: float | None = None,
        active: bool | None = None,
    ) -> dict[str, Any]:
        current = self.get_geofence(geofence_id)
        new_name = current["name"] if name is None else (str(name).strip() or current["name"])
        new_type = current["zone_type"] if zone_type is None else zone_type
        if new_type not in GEOFENCE_TYPES:
            raise GeofenceError(f"Invalid zone_type '{new_type}'.")
        new_sev = current["severity"] if severity is None else str(severity).strip().upper()
        if new_sev not in GEOFENCE_SEVERITIES:
            raise GeofenceError(f"Invalid severity '{new_sev}'.")

        new_shape = current["shape_type"] if shape_type is None else str(shape_type).strip().lower()
        new_poly = current["polygon"] if polygon is None else validate_polygon(polygon)
        c_lat = current["center_lat"] if center_lat is None else float(center_lat)
        c_lon = current["center_lon"] if center_lon is None else float(center_lon)
        rad = current["radius_m"] if radius_m is None else float(radius_m)

        new_active = current["active"] if active is None else bool(active)
        new_spd = current["speed_limit_kmph"] if speed_limit_kmph is None else float(speed_limit_kmph)
        if new_type == "Speed-Limit Zone" and (new_spd is None or new_spd <= 0):
            raise GeofenceError("Speed-Limit Zone requires a positive speed_limit_kmph.")

        now_iso = utc_now_iso()
        with self._lock:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    UPDATE geofences
                    SET name = ?, zone_type = ?, severity = ?, shape_type = ?,
                        center_lat = ?, center_lon = ?, radius_m = ?, speed_limit_kmph = ?,
                        polygon_json = ?, active = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_name, new_type, new_sev, new_shape, c_lat, c_lon,
                        rad, new_spd, json.dumps(new_poly), 1 if new_active else 0, now_iso, int(geofence_id),
                    ),
                )
        return self.get_geofence(geofence_id)

    def delete_geofence(self, geofence_id: int) -> None:
        self.get_geofence(geofence_id)
        with self._lock:
            with self.db.transaction() as conn:
                conn.execute("DELETE FROM geofences WHERE id = ?", (int(geofence_id),))
            for tid, inside_set in self._truck_inside.items():
                if int(geofence_id) in inside_set:
                    inside_set.discard(int(geofence_id))
                    self._save_persisted_state(tid)

    def reset_truck_state(self, truck_id: str) -> None:
        """Clear transition tracking for a truck (used when resetting Demo Mode)."""
        with self._lock:
            self._truck_inside.pop(truck_id, None)
            self._truck_had_gps.discard(truck_id)
            self._truck_gps_lost_alerted.discard(truck_id)
            self._truck_last_valid_gps.pop(truck_id, None)
            with self.db.transaction() as conn:
                conn.execute("DELETE FROM truck_geofence_state WHERE truck_id = ?", (truck_id,))

    def get_last_valid_gps(self, truck_id: str) -> dict[str, Any] | None:
        """Return preserved last known valid GPS coordinates (for stale display only)."""
        with self._lock:
            rec = self._truck_last_valid_gps.get(truck_id)
            return dict(rec) if rec else None

    def evaluate_truck(self, truck: dict[str, Any], data_source: str = "REAL") -> list[dict[str, Any]]:
        """Check truck GPS against all active geofences with hysteresis and GPS loss/recovery."""
        truck_id = str(truck["node_id"])
        geofences = [g for g in self.list_geofences() if g["active"]]
        now_iso = utc_now_iso()
        now_epoch = time.time()

        # Invalid or missing GPS: never use stale coordinates for geofence decisions
        if not truck.get("gps_fix") or not is_valid_gps_coord(truck.get("latitude"), truck.get("longitude")):
            with self._lock:
                if geofences and truck_id in self._truck_had_gps and truck_id not in self._truck_gps_lost_alerted:
                    last_rec = self._truck_last_valid_gps.get(truck_id)
                    elapsed = (now_epoch - last_rec["epoch"]) if last_rec else self.gps_loss_timeout_s
                    if elapsed >= self.gps_loss_timeout_s:
                        self._truck_gps_lost_alerted.add(truck_id)
                        self._save_persisted_state(truck_id)
                        msg = f"[{data_source}] GPS LOST for {truck_id} while geofence monitoring is active."
                        with self.db.transaction() as conn:
                            conn.execute(
                                """
                                INSERT INTO alerts (source, node_id, severity, category, message, created_at, data_source)
                                VALUES ('GEOFENCE', ?, 'WARNING', 'GPS_LOST_GEOFENCE', ?, ?, ?)
                                """,
                                (truck_id, msg, now_iso, data_source),
                            )
                        return [
                            {
                                "geofence_id": None,
                                "geofence_name": "System Geofence Monitor",
                                "zone_type": "System",
                                "truck_id": truck_id,
                                "event_type": "GPS_LOST_GEOFENCE",
                                "severity": "WARNING",
                                "message": msg,
                                "data_source": data_source,
                                "created_at": now_iso,
                            }
                        ]
            return []

        lat = float(truck["latitude"])
        lon = float(truck["longitude"])
        speed = truck.get("speed_kmph")
        events: list[dict[str, Any]] = []

        with self._lock:
            was_gps_lost = truck_id in self._truck_gps_lost_alerted
            self._truck_had_gps.add(truck_id)
            self._truck_gps_lost_alerted.discard(truck_id)
            self._truck_last_valid_gps[truck_id] = {
                "latitude": lat,
                "longitude": lon,
                "received_at": now_iso,
                "epoch": now_epoch,
            }

            if was_gps_lost:
                rec_msg = f"[{data_source}] GPS RECOVERED for {truck_id} at ({lat:.6f}, {lon:.6f})."
                with self.db.transaction() as conn:
                    conn.execute(
                        """
                        INSERT INTO alerts (source, node_id, severity, category, message, created_at, data_source, latitude, longitude)
                        VALUES ('GEOFENCE', ?, 'INFO', 'GPS_RECOVERED', ?, ?, ?, ?, ?)
                        """,
                        (truck_id, rec_msg, now_iso, data_source, lat, lon),
                    )
                events.append(
                    {
                        "geofence_id": None,
                        "geofence_name": "System Geofence Monitor",
                        "zone_type": "System",
                        "truck_id": truck_id,
                        "event_type": "GPS_RECOVERED",
                        "severity": "INFO",
                        "latitude": lat,
                        "longitude": lon,
                        "message": rec_msg,
                        "data_source": data_source,
                        "created_at": now_iso,
                    }
                )

            prev_inside = self._truck_inside.setdefault(truck_id, set())
            current_inside: set[int] = set()

            for gf in geofences:
                gid = int(gf["id"])
                was_inside = gid in prev_inside
                in_zone = point_in_geofence(lat, lon, gf)

                # Hysteresis: if already inside, stay inside until outside by >= hysteresis_m
                if was_inside and not in_zone and self.hysteresis_m > 0:
                    if distance_to_geofence_m(lat, lon, gf) < self.hysteresis_m:
                        in_zone = True

                if in_zone:
                    current_inside.add(gid)

                zone_type = gf["zone_type"]

                # State transition: ENTER
                if in_zone and not was_inside:
                    is_restricted = zone_type in ("Restricted Zone", "No-Entry Zone")
                    is_warning = zone_type in ("Warning Zone", "Dangerous Slope Zone")
                    ev_type = "RESTRICTED_ZONE_ENTRY" if is_restricted else "GEOFENCE_ENTER"
                    if is_restricted:
                        sev = "CRITICAL"
                    elif is_warning:
                        sev = "WARNING"
                    elif zone_type == "Safe Zone":
                        sev = "INFO"
                    else:
                        sev = gf["severity"]

                    msg = (
                        f"[{data_source}] Truck {truck_id} entered {zone_type} '{gf['name']}' "
                        f"at ({lat:.6f}, {lon:.6f})."
                    )
                    self._persist_event(gid, gf["name"], zone_type, truck_id, ev_type, sev, lat, lon, speed, msg, now_iso, data_source)
                    events.append(
                        {
                            "geofence_id": gid,
                            "geofence_name": gf["name"],
                            "zone_type": zone_type,
                            "truck_id": truck_id,
                            "event_type": ev_type,
                            "severity": sev,
                            "latitude": lat,
                            "longitude": lon,
                            "message": msg,
                            "data_source": data_source,
                            "created_at": now_iso,
                        }
                    )

                # State transition: EXIT
                elif not in_zone and was_inside:
                    is_exit_boundary = zone_type in ("Exit Boundary", "Safe Zone")
                    sev = "WARNING" if is_exit_boundary else "INFO"
                    msg = f"[{data_source}] Truck {truck_id} exited {zone_type} '{gf['name']}' at ({lat:.6f}, {lon:.6f})."
                    self._persist_event(gid, gf["name"], zone_type, truck_id, "GEOFENCE_EXIT", sev, lat, lon, speed, msg, now_iso, data_source)
                    events.append(
                        {
                            "geofence_id": gid,
                            "geofence_name": gf["name"],
                            "zone_type": zone_type,
                            "truck_id": truck_id,
                            "event_type": "GEOFENCE_EXIT",
                            "severity": sev,
                            "latitude": lat,
                            "longitude": lon,
                            "message": msg,
                            "data_source": data_source,
                            "created_at": now_iso,
                        }
                    )

                # Speed-Limit Zone check while inside (with cooldown)
                if in_zone and zone_type == "Speed-Limit Zone" and gf.get("speed_limit_kmph") and speed is not None:
                    limit = float(gf["speed_limit_kmph"])
                    if float(speed) > limit:
                        last_t = self._last_speed_alert.get((truck_id, gid), 0.0)
                        if now_epoch - last_t >= self.speed_cooldown_s:
                            self._last_speed_alert[(truck_id, gid)] = now_epoch
                            msg = (
                                f"[{data_source}] Truck {truck_id} exceeded speed limit ({float(speed):.1f} > {limit:.1f} km/h) "
                                f"in '{gf['name']}'."
                            )
                            self._persist_event(
                                gid, gf["name"], zone_type, truck_id,
                                "SPEED_LIMIT_EXCEEDED", "WARNING", lat, lon, speed, msg, now_iso, data_source
                            )
                            events.append(
                                {
                                    "geofence_id": gid,
                                    "geofence_name": gf["name"],
                                    "zone_type": zone_type,
                                    "truck_id": truck_id,
                                    "event_type": "SPEED_LIMIT_EXCEEDED",
                                    "severity": "WARNING",
                                    "latitude": lat,
                                    "longitude": lon,
                                    "message": msg,
                                    "data_source": data_source,
                                    "created_at": now_iso,
                                }
                            )

            self._truck_inside[truck_id] = current_inside
            self._save_persisted_state(truck_id)

        return events

    def _persist_event(
        self,
        geofence_id: int,
        geofence_name: str,
        zone_type: str,
        truck_id: str,
        event_type: str,
        severity: str,
        lat: float,
        lon: float,
        speed_kmph: float | None,
        details: str,
        created_at: str,
        data_source: str = "REAL",
    ) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO geofence_events (
                    geofence_id, geofence_name, zone_type, truck_id, event_type,
                    severity, latitude, longitude, speed_kmph, details, created_at, data_source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    geofence_id, geofence_name, zone_type, truck_id, event_type,
                    severity, float(lat), float(lon), speed_kmph, details, created_at, data_source,
                ),
            )
            conn.execute(
                """
                INSERT INTO alerts (
                    source, node_id, severity, category, message, created_at,
                    data_source, geofence_id, latitude, longitude
                ) VALUES ('GEOFENCE', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (truck_id, severity, event_type, details, created_at, data_source, geofence_id, float(lat), float(lon)),
            )

    def get_events(self, limit: int = 100) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._lock:
            with self.db.transaction() as conn:
                rows = conn.execute(
                    """
                    SELECT id, geofence_id, geofence_name, zone_type, truck_id, event_type,
                           severity, latitude, longitude, speed_kmph, details, created_at,
                           COALESCE(data_source, 'REAL') AS data_source
                    FROM geofence_events
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def get_inside_map(self) -> dict[str, list[int]]:
        with self._lock:
            return {tid: sorted(list(gids)) for tid, gids in self._truck_inside.items()}

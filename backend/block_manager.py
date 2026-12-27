"""Virtual 50m Road Block Management Engine with Geographic Polygon Containment."""

from __future__ import annotations

import json
import threading
from typing import Any

from backend.config import Config
from backend.data_processor import utc_now_iso
from backend.database import DatabaseManager
from backend.geofencing import (
    distance_to_polygon_m,
    point_in_polygon,
    segment_to_corridor_polygon,
    validate_polygon,
)
from backend.models import BLOCK_STATUSES, is_valid_gps_coord

VALID_BLOCK_STATUSES = BLOCK_STATUSES


class BlockError(ValueError):
    status_code: int = 400


class BlockNotFoundError(BlockError):
    status_code = 404


class BlockConflictError(BlockError):
    status_code = 409


class BlockManager:
    """Thread-safe manager for polygon-based 50-metre virtual road blocks."""

    def __init__(self, db: DatabaseManager, approach_warning_m: float = 50.0) -> None:
        self.db = db
        self.approach_warning_m = approach_warning_m
        self._lock = threading.RLock()

    @staticmethod
    def _validate_block_id(block_id: Any) -> str:
        if block_id is None or not str(block_id).strip():
            raise BlockError("block_id is required.")
        cleaned = str(block_id).strip()
        if len(cleaned) > 48:
            raise BlockError("block_id must be at most 48 characters.")
        return cleaned

    @staticmethod
    def _validate_truck_id(truck_id: Any) -> str:
        if truck_id is None or not str(truck_id).strip():
            raise BlockError("truck_id is required.")
        return str(truck_id).strip()[:64]

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        item = dict(row)
        poly_raw = item.pop("polygon_json", None)
        if poly_raw:
            try:
                item["polygon"] = json.loads(poly_raw)
            except Exception:
                item["polygon"] = None
        else:
            item["polygon"] = segment_to_corridor_polygon(
                float(item["start_lat"]),
                float(item["start_lon"]),
                float(item["end_lat"]),
                float(item["end_lon"]),
            )
        return item

    def create_block(
        self,
        block_id: str,
        name: str = "",
        start_lat: float | None = None,
        start_lon: float | None = None,
        end_lat: float | None = None,
        end_lon: float | None = None,
        polygon: list[list[float]] | None = None,
        length_m: float | None = None,
        status: str = "FREE",
        notes: str = "",
    ) -> dict[str, Any]:
        """Define a new virtual road block using polygon or start/end GPS coordinates."""
        bid = self._validate_block_id(block_id)
        bname = str(name).strip() if name else bid

        clean_poly: list[list[float]]
        if polygon is not None:
            clean_poly = validate_polygon(polygon)
            s_lat, s_lon = clean_poly[0][0], clean_poly[0][1]
            mid_idx = len(clean_poly) // 2
            e_lat, e_lon = clean_poly[mid_idx][0], clean_poly[mid_idx][1]
        else:
            try:
                s_lat = float(start_lat)
                s_lon = float(start_lon)
                e_lat = float(end_lat)
                e_lon = float(end_lon)
            except (TypeError, ValueError) as exc:
                raise BlockError("Start and end coordinates (or polygon) must be valid numbers.") from exc
            if not is_valid_gps_coord(s_lat, s_lon) or not is_valid_gps_coord(e_lat, e_lon):
                raise BlockError("Start and end GPS coordinates must be valid non-zero Earth coordinates.")
            clean_poly = segment_to_corridor_polygon(s_lat, s_lon, e_lat, e_lon)

        seg_len = Config.BLOCK_LENGTH_METERS if length_m is None else float(length_m)
        if seg_len <= 0:
            raise BlockError("length_m must be positive.")

        init_status = str(status or "FREE").strip().upper()
        if init_status not in VALID_BLOCK_STATUSES:
            raise BlockError(f"Invalid status '{init_status}'.")

        now_iso = utc_now_iso()
        with self._lock:
            with self.db.transaction() as conn:
                existing = conn.execute(
                    "SELECT block_id FROM road_blocks WHERE block_id = ?",
                    (bid,),
                ).fetchone()
                if existing is not None:
                    raise BlockConflictError(f"Road block '{bid}' already exists.")

                conn.execute(
                    """
                    INSERT INTO road_blocks (
                        block_id, name, start_lat, start_lon, end_lat, end_lon,
                        polygon_json, length_m, status, reserved_by, occupied_by,
                        reserved_at, updated_at, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?)
                    """,
                    (
                        bid, bname, s_lat, s_lon, e_lat, e_lon,
                        json.dumps(clean_poly), seg_len, init_status, now_iso, str(notes or ""),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO block_events (
                        block_id, action, truck_id, previous_status, new_status, details, created_at
                    ) VALUES (?, 'CREATE', NULL, NULL, ?, ?, ?)
                    """,
                    (bid, init_status, f"Created {seg_len:.1f}m block '{bname}'", now_iso),
                )
        return self.get_block(bid)

    def upsert_block(self, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Create a block if it does not exist, or update it if it does."""
        bid = self._validate_block_id(body.get("block_id"))
        try:
            self.get_block(bid)
            exists = True
        except BlockNotFoundError:
            exists = False

        if not exists:
            blk = self.create_block(
                block_id=bid,
                name=body.get("name", bid),
                start_lat=body.get("start_lat"),
                start_lon=body.get("start_lon"),
                end_lat=body.get("end_lat"),
                end_lon=body.get("end_lon"),
                polygon=body.get("polygon"),
                length_m=body.get("length_m"),
                status=body.get("status", "FREE"),
                notes=body.get("notes", ""),
            )
            return blk, True

        blk = self.edit_block(
            block_id=bid,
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
            blk = self.set_block_status(bid, body["status"], notes=body.get("notes"))
        return blk, False

    def list_blocks(self) -> list[dict[str, Any]]:
        with self._lock:
            with self.db.transaction() as conn:
                rows = conn.execute(
                    """
                    SELECT block_id, name, start_lat, start_lon, end_lat, end_lon,
                           polygon_json, length_m, status, reserved_by, occupied_by,
                           reserved_at, updated_at, notes
                    FROM road_blocks
                    ORDER BY block_id ASC
                    """
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_block(self, block_id: str) -> dict[str, Any]:
        bid = self._validate_block_id(block_id)
        with self._lock:
            with self.db.transaction() as conn:
                row = conn.execute(
                    """
                    SELECT block_id, name, start_lat, start_lon, end_lat, end_lon,
                           polygon_json, length_m, status, reserved_by, occupied_by,
                           reserved_at, updated_at, notes
                    FROM road_blocks
                    WHERE block_id = ?
                    """,
                    (bid,),
                ).fetchone()
        if row is None:
            raise BlockNotFoundError(f"Road block '{bid}' not found.")
        return self._row_to_dict(row)

    def edit_block(
        self,
        block_id: str,
        name: str | None = None,
        start_lat: float | None = None,
        start_lon: float | None = None,
        end_lat: float | None = None,
        end_lon: float | None = None,
        polygon: list[list[float]] | None = None,
        length_m: float | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        bid = self._validate_block_id(block_id)
        current = self.get_block(bid)

        new_name = current["name"] if name is None else (str(name).strip() or current["name"])
        if polygon is not None:
            clean_poly = validate_polygon(polygon)
            s_lat, s_lon = clean_poly[0][0], clean_poly[0][1]
            mid_idx = len(clean_poly) // 2
            e_lat, e_lon = clean_poly[mid_idx][0], clean_poly[mid_idx][1]
        else:
            try:
                s_lat = current["start_lat"] if start_lat is None else float(start_lat)
                s_lon = current["start_lon"] if start_lon is None else float(start_lon)
                e_lat = current["end_lat"] if end_lat is None else float(end_lat)
                e_lon = current["end_lon"] if end_lon is None else float(end_lon)
            except (TypeError, ValueError) as exc:
                raise BlockError("Coordinates must be valid numbers.") from exc
            if not is_valid_gps_coord(s_lat, s_lon) or not is_valid_gps_coord(e_lat, e_lon):
                raise BlockError("Start and end GPS coordinates must be valid non-zero Earth coordinates.")
            if any(v is not None for v in (start_lat, start_lon, end_lat, end_lon)):
                clean_poly = segment_to_corridor_polygon(s_lat, s_lon, e_lat, e_lon)
            else:
                clean_poly = current["polygon"]

        seg_len = current["length_m"] if length_m is None else float(length_m)
        if seg_len <= 0:
            raise BlockError("length_m must be positive.")

        new_notes = current["notes"] if notes is None else str(notes)
        now_iso = utc_now_iso()

        with self._lock:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    UPDATE road_blocks
                    SET name = ?, start_lat = ?, start_lon = ?, end_lat = ?, end_lon = ?,
                        polygon_json = ?, length_m = ?, notes = ?, updated_at = ?
                    WHERE block_id = ?
                    """,
                    (new_name, s_lat, s_lon, e_lat, e_lon, json.dumps(clean_poly), seg_len, new_notes, now_iso, bid),
                )
                conn.execute(
                    """
                    INSERT INTO block_events (
                        block_id, action, truck_id, previous_status, new_status, details, created_at
                    ) VALUES (?, 'EDIT', NULL, ?, ?, ?, ?)
                    """,
                    (bid, current["status"], current["status"], f"Edited block '{new_name}'", now_iso),
                )
        return self.get_block(bid)

    def update_truck_block_occupancy(
        self,
        truck_id: str,
        lat: float,
        lon: float,
    ) -> tuple[str | None, list[dict[str, Any]]]:
        """Determine which virtual block polygon contains (lat, lon).

        Automatically occupies the current block, releases the truck's previous block,
        and returns (current_block_id, block_alerts).
        """
        if not is_valid_gps_coord(lat, lon):
            return None, []

        tid = self._validate_truck_id(truck_id)
        now_iso = utc_now_iso()
        block_alerts: list[dict[str, Any]] = []
        current_block_id: str | None = None

        with self._lock:
            blocks = self.list_blocks()
            for blk in blocks:
                poly = blk.get("polygon") or []
                if point_in_polygon(lat, lon, poly):
                    current_block_id = blk["block_id"]
                    break

            with self.db.transaction() as conn:
                # Release any previously occupied blocks by this truck that it has now left
                for blk in blocks:
                    bid = blk["block_id"]
                    if blk.get("occupied_by") == tid and bid != current_block_id:
                        conn.execute(
                            """
                            UPDATE road_blocks
                            SET status = 'FREE', occupied_by = NULL, reserved_by = NULL,
                                reserved_at = NULL, updated_at = ?
                            WHERE block_id = ? AND status = 'OCCUPIED'
                            """,
                            (now_iso, bid),
                        )
                        conn.execute(
                            """
                            INSERT INTO block_events (
                                block_id, action, truck_id, previous_status, new_status, details, created_at
                            ) VALUES (?, 'AUTO_RELEASE', ?, 'OCCUPIED', 'FREE', ?, ?)
                            """,
                            (bid, tid, f"Truck {tid} exited block {bid}", now_iso),
                        )

                # Handle entry into current_block_id
                if current_block_id is not None:
                    blk = next(b for b in blocks if b["block_id"] == current_block_id)
                    st = blk["status"]
                    occ_by = blk.get("occupied_by")

                    if st in ("RESTRICTED", "BLOCKED"):
                        msg = f"CRITICAL: Truck {tid} entered {st} road block {current_block_id} ({blk['name']})!"
                        block_alerts.append(
                            {
                                "source": "BLOCK",
                                "node_id": tid,
                                "severity": "CRITICAL",
                                "category": "RESTRICTED_BLOCK_ENTRY",
                                "message": msg,
                                "created_at": now_iso,
                            }
                        )
                    elif st == "OCCUPIED" and occ_by and occ_by != tid:
                        msg = (
                            f"CONFLICT: Truck {tid} entered block {current_block_id} "
                            f"already occupied by Truck {occ_by}!"
                        )
                        block_alerts.append(
                            {
                                "source": "BLOCK",
                                "node_id": tid,
                                "severity": "CRITICAL",
                                "category": "BLOCK_OCCUPANCY_CONFLICT",
                                "message": msg,
                                "created_at": now_iso,
                            }
                        )
                    elif st in ("FREE", "AVAILABLE", "RESERVED") and occ_by != tid:
                        conn.execute(
                            """
                            UPDATE road_blocks
                            SET status = 'OCCUPIED', occupied_by = ?, updated_at = ?
                            WHERE block_id = ?
                            """,
                            (tid, now_iso, current_block_id),
                        )
                        conn.execute(
                            """
                            INSERT INTO block_events (
                                block_id, action, truck_id, previous_status, new_status, details, created_at
                            ) VALUES (?, 'AUTO_OCCUPY', ?, ?, 'OCCUPIED', ?, ?)
                            """,
                            (current_block_id, tid, st, f"Truck {tid} entered block {current_block_id}", now_iso),
                        )

                # Check approach to any RESTRICTED / BLOCKED block
                for blk in blocks:
                    if blk["block_id"] == current_block_id:
                        continue
                    if blk["status"] in ("RESTRICTED", "BLOCKED"):
                        dist_m = distance_to_polygon_m(lat, lon, blk.get("polygon") or [])
                        if 0 < dist_m <= self.approach_warning_m:
                            block_alerts.append(
                                {
                                    "source": "BLOCK",
                                    "node_id": tid,
                                    "severity": "WARNING",
                                    "category": "RESTRICTED_BLOCK_APPROACH",
                                    "message": (
                                        f"Truck {tid} approaching {blk['status']} block {blk['block_id']} "
                                        f"({dist_m:.1f} m away)."
                                    ),
                                    "created_at": now_iso,
                                }
                            )

        return current_block_id, block_alerts

    def reserve_block(self, block_id: str, truck_id: str) -> dict[str, Any]:
        bid = self._validate_block_id(block_id)
        tid = self._validate_truck_id(truck_id)
        now_iso = utc_now_iso()

        with self._lock:
            with self.db.transaction() as conn:
                row = conn.execute(
                    "SELECT status, reserved_by, occupied_by FROM road_blocks WHERE block_id = ?",
                    (bid,),
                ).fetchone()
                if row is None:
                    raise BlockNotFoundError(f"Road block '{bid}' not found.")

                current_status = row["status"]
                if current_status not in ("FREE", "AVAILABLE"):
                    holder = row["occupied_by"] or row["reserved_by"] or "system"
                    raise BlockConflictError(
                        f"Block '{bid}' cannot be reserved: status is {current_status} (held by {holder})."
                    )

                conn.execute(
                    """
                    UPDATE road_blocks
                    SET status = 'RESERVED', reserved_by = ?, occupied_by = NULL,
                        reserved_at = ?, updated_at = ?
                    WHERE block_id = ?
                    """,
                    (tid, now_iso, now_iso, bid),
                )
                conn.execute(
                    """
                    INSERT INTO block_events (
                        block_id, action, truck_id, previous_status, new_status, details, created_at
                    ) VALUES (?, 'RESERVE', ?, ?, 'RESERVED', ?, ?)
                    """,
                    (bid, tid, current_status, f"Reserved by truck {tid}", now_iso),
                )
        return self.get_block(bid)

    def occupy_block(self, block_id: str, truck_id: str) -> dict[str, Any]:
        bid = self._validate_block_id(block_id)
        tid = self._validate_truck_id(truck_id)
        now_iso = utc_now_iso()

        with self._lock:
            with self.db.transaction() as conn:
                row = conn.execute(
                    "SELECT status, reserved_by, occupied_by, reserved_at FROM road_blocks WHERE block_id = ?",
                    (bid,),
                ).fetchone()
                if row is None:
                    raise BlockNotFoundError(f"Road block '{bid}' not found.")

                current_status = row["status"]
                reserved_by = row["reserved_by"]
                occupied_by = row["occupied_by"]

                if current_status in ("RESTRICTED", "BLOCKED", "WARNING"):
                    raise BlockConflictError(f"Block '{bid}' is {current_status} and cannot be occupied.")
                if current_status == "OCCUPIED" and occupied_by != tid:
                    raise BlockConflictError(f"Block '{bid}' is already occupied by truck '{occupied_by}'.")
                if current_status == "RESERVED" and reserved_by != tid:
                    raise BlockConflictError(f"Block '{bid}' is reserved by another truck '{reserved_by}'.")

                reserved_at = row["reserved_at"] or now_iso
                conn.execute(
                    """
                    UPDATE road_blocks
                    SET status = 'OCCUPIED', reserved_by = COALESCE(reserved_by, ?),
                        occupied_by = ?, reserved_at = ?, updated_at = ?
                    WHERE block_id = ?
                    """,
                    (tid, tid, reserved_at, now_iso, bid),
                )
                conn.execute(
                    """
                    INSERT INTO block_events (
                        block_id, action, truck_id, previous_status, new_status, details, created_at
                    ) VALUES (?, 'OCCUPY', ?, ?, 'OCCUPIED', ?, ?)
                    """,
                    (bid, tid, current_status, f"Occupied by truck {tid}", now_iso),
                )
        return self.get_block(bid)

    def release_block(self, block_id: str, truck_id: str | None = None, force: bool = False) -> dict[str, Any]:
        bid = self._validate_block_id(block_id)
        now_iso = utc_now_iso()

        with self._lock:
            with self.db.transaction() as conn:
                row = conn.execute(
                    "SELECT status, reserved_by, occupied_by FROM road_blocks WHERE block_id = ?",
                    (bid,),
                ).fetchone()
                if row is None:
                    raise BlockNotFoundError(f"Road block '{bid}' not found.")

                current_status = row["status"]
                holder = row["occupied_by"] or row["reserved_by"]

                if not force and truck_id is not None and holder is not None and holder != str(truck_id).strip():
                    raise BlockConflictError(
                        f"Block '{bid}' is held by '{holder}', cannot be released by '{truck_id}'."
                    )

                conn.execute(
                    """
                    UPDATE road_blocks
                    SET status = 'FREE', reserved_by = NULL, occupied_by = NULL,
                        reserved_at = NULL, updated_at = ?
                    WHERE block_id = ?
                    """,
                    (now_iso, bid),
                )
                conn.execute(
                    """
                    INSERT INTO block_events (
                        block_id, action, truck_id, previous_status, new_status, details, created_at
                    ) VALUES (?, 'RELEASE', ?, ?, 'FREE', ?, ?)
                    """,
                    (bid, truck_id or holder, current_status, "Released to FREE", now_iso),
                )
        return self.get_block(bid)

    def set_block_status(self, block_id: str, status: str, notes: str | None = None) -> dict[str, Any]:
        bid = self._validate_block_id(block_id)
        new_status = str(status or "").strip().upper()
        if new_status not in VALID_BLOCK_STATUSES:
            raise BlockError(f"Invalid status '{new_status}'. Must be one of {VALID_BLOCK_STATUSES}.")

        now_iso = utc_now_iso()
        with self._lock:
            with self.db.transaction() as conn:
                row = conn.execute(
                    "SELECT status, notes FROM road_blocks WHERE block_id = ?",
                    (bid,),
                ).fetchone()
                if row is None:
                    raise BlockNotFoundError(f"Road block '{bid}' not found.")

                prev_status = row["status"]
                updated_notes = row["notes"] if notes is None else str(notes)

                if new_status in ("FREE", "AVAILABLE"):
                    conn.execute(
                        """
                        UPDATE road_blocks
                        SET status = ?, reserved_by = NULL, occupied_by = NULL,
                            reserved_at = NULL, updated_at = ?, notes = ?
                        WHERE block_id = ?
                        """,
                        (new_status, now_iso, updated_notes, bid),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE road_blocks
                        SET status = ?, updated_at = ?, notes = ?
                        WHERE block_id = ?
                        """,
                        (new_status, now_iso, updated_notes, bid),
                    )

                conn.execute(
                    """
                    INSERT INTO block_events (
                        block_id, action, truck_id, previous_status, new_status, details, created_at
                    ) VALUES (?, 'STATUS_UPDATE', NULL, ?, ?, ?, ?)
                    """,
                    (bid, prev_status, new_status, updated_notes or f"Status set to {new_status}", now_iso),
                )
        return self.get_block(bid)

    def delete_block(self, block_id: str) -> None:
        bid = self._validate_block_id(block_id)
        now_iso = utc_now_iso()
        with self._lock:
            with self.db.transaction() as conn:
                row = conn.execute(
                    "SELECT status FROM road_blocks WHERE block_id = ?",
                    (bid,),
                ).fetchone()
                if row is None:
                    raise BlockNotFoundError(f"Road block '{bid}' not found.")
                conn.execute("DELETE FROM road_blocks WHERE block_id = ?", (bid,))
                conn.execute(
                    """
                    INSERT INTO block_events (
                        block_id, action, truck_id, previous_status, new_status, details, created_at
                    ) VALUES (?, 'DELETE', NULL, ?, 'DELETED', 'Block removed', ?)
                    """,
                    (bid, row["status"], now_iso),
                )

    def get_summary(self) -> dict[str, int]:
        blocks = self.list_blocks()
        summary = {
            "total": len(blocks),
            "free": 0,
            "available": 0,
            "occupied": 0,
            "restricted": 0,
            "reserved": 0,
            "warning": 0,
            "blocked": 0,
            "active_blocks": 0,
        }
        for blk in blocks:
            st = blk["status"]
            if st in ("FREE", "AVAILABLE"):
                summary["free"] += 1
                summary["available"] += 1
            elif st == "OCCUPIED":
                summary["occupied"] += 1
                summary["active_blocks"] += 1
            elif st in ("RESTRICTED", "BLOCKED"):
                summary["restricted"] += 1
                summary["blocked"] += 1
                summary["active_blocks"] += 1
            elif st == "RESERVED":
                summary["reserved"] += 1
                summary["active_blocks"] += 1
            elif st == "WARNING":
                summary["warning"] += 1
                summary["active_blocks"] += 1
        return summary

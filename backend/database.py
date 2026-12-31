"""Thread-safe SQLite database layer for FOGBLOCK Smart Mine Haul Road Safety."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from backend.config import Config


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS truck_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    node_id TEXT NOT NULL,
    message_number INTEGER,
    received_at TEXT NOT NULL,
    received_epoch REAL NOT NULL,
    gps_fix INTEGER NOT NULL,
    latitude REAL,
    longitude REAL,
    gps_age_ms INTEGER,
    satellites INTEGER,
    speed_kmph REAL,
    mpu_available INTEGER,
    distance_cm REAL,
    accel_x REAL,
    accel_y REAL,
    accel_z REAL,
    gyro_x REAL,
    gyro_y REAL,
    gyro_z REAL,
    roll REAL,
    pitch REAL,
    dynamic_accel_g REAL,
    tilt_warning INTEGER DEFAULT 0,
    tilt_critical INTEGER DEFAULT 0,
    obstacle_warning INTEGER DEFAULT 0,
    obstacle_critical INTEGER DEFAULT 0,
    current_block_id TEXT,
    movement TEXT,
    status TEXT,
    raw_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_truck_readings_node_time
    ON truck_readings (node_id, received_epoch DESC);

CREATE TABLE IF NOT EXISTS roadside_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    node_id TEXT NOT NULL,
    received_at TEXT NOT NULL,
    received_epoch REAL NOT NULL,
    temperature_c REAL,
    humidity_percent REAL,
    light_raw INTEGER,
    light_percent REAL,
    dark INTEGER,
    white_led INTEGER,
    raw_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_roadside_readings_node_time
    ON roadside_readings (node_id, received_epoch DESC);

CREATE TABLE IF NOT EXISTS roadside_locations (
    node_id TEXT PRIMARY KEY,
    name TEXT DEFAULT '',
    latitude REAL,
    longitude REAL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS road_blocks (
    block_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    start_lat REAL NOT NULL,
    start_lon REAL NOT NULL,
    end_lat REAL NOT NULL,
    end_lon REAL NOT NULL,
    polygon_json TEXT,
    length_m REAL NOT NULL DEFAULT 50.0,
    status TEXT NOT NULL DEFAULT 'FREE'
        CHECK (status IN ('FREE', 'OCCUPIED', 'RESTRICTED', 'AVAILABLE', 'RESERVED', 'WARNING', 'BLOCKED')),
    reserved_by TEXT,
    occupied_by TEXT,
    reserved_at TEXT,
    updated_at TEXT NOT NULL,
    notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS block_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    block_id TEXT NOT NULL,
    action TEXT NOT NULL,
    truck_id TEXT,
    previous_status TEXT,
    new_status TEXT NOT NULL,
    details TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_block_events_block_time
    ON block_events (block_id, id DESC);

CREATE TABLE IF NOT EXISTS geofences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    zone_type TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('CRITICAL', 'WARNING', 'INFO')),
    shape_type TEXT NOT NULL DEFAULT 'polygon',
    center_lat REAL,
    center_lon REAL,
    radius_m REAL,
    speed_limit_kmph REAL,
    polygon_json TEXT NOT NULL DEFAULT '[]',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS geofence_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    geofence_id INTEGER NOT NULL,
    geofence_name TEXT NOT NULL,
    zone_type TEXT NOT NULL,
    truck_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    latitude REAL,
    longitude REAL,
    speed_kmph REAL,
    details TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_geofence_events_time
    ON geofence_events (id DESC);

CREATE TABLE IF NOT EXISTS truck_geofence_state (
    truck_id TEXT PRIMARY KEY,
    inside_json TEXT NOT NULL DEFAULT '[]',
    had_gps INTEGER NOT NULL DEFAULT 0,
    gps_lost_alerted INTEGER NOT NULL DEFAULT 0,
    last_valid_lat REAL,
    last_valid_lon REAL,
    last_valid_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    node_id TEXT,
    severity TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'CRITICAL')),
    category TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL,
    acknowledged INTEGER NOT NULL DEFAULT 0,
    acknowledged_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_alerts_time
    ON alerts (id DESC);
"""


class DatabaseManager:
    """Thread-safe wrapper around SQLite operations for FOGBLOCK."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else Config.DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Provide a serialized, transactional SQLite connection."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("PRAGMA foreign_keys=ON;")
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(SCHEMA_SQL)
                self._migrate_existing_tables(conn)
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def _migrate_existing_tables(conn: sqlite3.Connection) -> None:
        """Safely add new columns to pre-existing SQLite databases without data loss."""
        migrations = {
            "truck_readings": [
                ("message_number", "INTEGER"),
                ("gps_age_ms", "INTEGER"),
                ("satellites", "INTEGER"),
                ("mpu_available", "INTEGER"),
                ("tilt_warning", "INTEGER DEFAULT 0"),
                ("tilt_critical", "INTEGER DEFAULT 0"),
                ("obstacle_warning", "INTEGER DEFAULT 0"),
                ("obstacle_critical", "INTEGER DEFAULT 0"),
                ("current_block_id", "TEXT"),
            ],
            "road_blocks": [
                ("polygon_json", "TEXT"),
            ],
            "alerts": [
                ("acknowledged_at", "TEXT"),
                ("data_source", "TEXT DEFAULT 'REAL'"),
                ("geofence_id", "INTEGER"),
                ("latitude", "REAL"),
                ("longitude", "REAL"),
            ],
            "geofences": [
                ("shape_type", "TEXT NOT NULL DEFAULT 'polygon'"),
                ("center_lat", "REAL"),
                ("center_lon", "REAL"),
                ("radius_m", "REAL"),
            ],
            "geofence_events": [
                ("data_source", "TEXT DEFAULT 'REAL'"),
            ],
        }
        for table, cols in migrations.items():
            existing = {
                row["name"]
                for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            for col_name, col_type in cols:
                if col_name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}")

    def health_check(self) -> bool:
        try:
            with self.transaction() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except Exception:
            return False

    def insert_truck_reading(self, data: dict[str, Any]) -> int:
        with self.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO truck_readings (
                    node_id, message_number, received_at, received_epoch, gps_fix,
                    latitude, longitude, gps_age_ms, satellites, speed_kmph,
                    mpu_available, distance_cm,
                    accel_x, accel_y, accel_z,
                    gyro_x, gyro_y, gyro_z,
                    roll, pitch, dynamic_accel_g,
                    tilt_warning, tilt_critical, obstacle_warning, obstacle_critical,
                    current_block_id, movement, status, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["node_id"],
                    data.get("message_number"),
                    data["received_at"],
                    data["received_epoch"],
                    1 if data["gps_fix"] else 0,
                    data.get("latitude"),
                    data.get("longitude"),
                    data.get("gps_age_ms"),
                    data.get("satellites"),
                    data.get("speed_kmph"),
                    None if data.get("mpu_available") is None else (1 if data["mpu_available"] else 0),
                    data.get("distance_cm"),
                    data.get("accel_x"),
                    data.get("accel_y"),
                    data.get("accel_z"),
                    data.get("gyro_x"),
                    data.get("gyro_y"),
                    data.get("gyro_z"),
                    data.get("roll"),
                    data.get("pitch"),
                    data.get("dynamic_accel_g"),
                    1 if data.get("tilt_warning") else 0,
                    1 if data.get("tilt_critical") else 0,
                    1 if data.get("obstacle_warning") else 0,
                    1 if data.get("obstacle_critical") else 0,
                    data.get("current_block_id"),
                    data.get("movement"),
                    data.get("status"),
                    json.dumps(data.get("raw_payload", {}), separators=(",", ":")),
                ),
            )
            return int(cursor.lastrowid)

    def insert_roadside_reading(self, data: dict[str, Any]) -> int:
        with self.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO roadside_readings (
                    node_id, received_at, received_epoch,
                    temperature_c, humidity_percent, light_raw,
                    light_percent, dark, white_led, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["node_id"],
                    data["received_at"],
                    data["received_epoch"],
                    data.get("temperature_c"),
                    data.get("humidity_percent"),
                    data.get("light_raw"),
                    data.get("light_percent"),
                    None if data.get("dark") is None else (1 if data["dark"] else 0),
                    None if data.get("white_led") is None else (1 if data["white_led"] else 0),
                    json.dumps(data.get("raw_payload", {}), separators=(",", ":")),
                ),
            )
            return int(cursor.lastrowid)

    def set_roadside_location(self, node_id: str, name: str, lat: float, lon: float, updated_at: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO roadside_locations (node_id, name, latitude, longitude, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(node_id) DO UPDATE SET
                    name = excluded.name,
                    latitude = excluded.latitude,
                    longitude = excluded.longitude,
                    updated_at = excluded.updated_at
                """,
                (str(node_id), name, float(lat), float(lon), updated_at),
            )

    def get_roadside_locations(self) -> dict[str, dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute("SELECT node_id, name, latitude, longitude, updated_at FROM roadside_locations").fetchall()
        return {r["node_id"]: dict(r) for r in rows}

    def get_recent_truck_readings(self, limit: int = 100, node_id: str | None = None) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        with self.transaction() as conn:
            if node_id:
                rows = conn.execute(
                    """
                    SELECT id, node_id, message_number, received_at, received_epoch, gps_fix,
                           latitude, longitude, gps_age_ms, satellites, speed_kmph, mpu_available,
                           distance_cm, accel_x, accel_y, accel_z, gyro_x, gyro_y, gyro_z,
                           roll, pitch, dynamic_accel_g, tilt_warning, tilt_critical,
                           obstacle_warning, obstacle_critical, current_block_id, movement, status
                    FROM truck_readings
                    WHERE node_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (str(node_id), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, node_id, message_number, received_at, received_epoch, gps_fix,
                           latitude, longitude, gps_age_ms, satellites, speed_kmph, mpu_available,
                           distance_cm, accel_x, accel_y, accel_z, gyro_x, gyro_y, gyro_z,
                           roll, pitch, dynamic_accel_g, tilt_warning, tilt_critical,
                           obstacle_warning, obstacle_critical, current_block_id, movement, status
                    FROM truck_readings
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        results = [dict(r) for r in rows]
        for row in results:
            row["gps_fix"] = bool(row["gps_fix"])
            for bcol in ("tilt_warning", "tilt_critical", "obstacle_warning", "obstacle_critical"):
                row[bcol] = bool(row[bcol])
            if row["mpu_available"] is not None:
                row["mpu_available"] = bool(row["mpu_available"])
        return results

    def get_recent_roadside_readings(self, limit: int = 100, node_id: str | None = None) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        with self.transaction() as conn:
            if node_id:
                rows = conn.execute(
                    """
                    SELECT id, node_id, received_at, received_epoch,
                           temperature_c, humidity_percent, light_raw,
                           light_percent, dark, white_led
                    FROM roadside_readings
                    WHERE node_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (str(node_id), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, node_id, received_at, received_epoch,
                           temperature_c, humidity_percent, light_raw,
                           light_percent, dark, white_led
                    FROM roadside_readings
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        results = [dict(r) for r in rows]
        for row in results:
            if row["dark"] is not None:
                row["dark"] = bool(row["dark"])
            if row["white_led"] is not None:
                row["white_led"] = bool(row["white_led"])
        return results

    def insert_alert(
        self,
        source: str,
        node_id: str | None,
        severity: str,
        category: str,
        message: str,
        created_at: str,
        data_source: str = "REAL",
        geofence_id: int | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
    ) -> int:
        with self.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO alerts (
                    source, node_id, severity, category, message, created_at,
                    data_source, geofence_id, latitude, longitude
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (source, node_id, severity, category, message, created_at, data_source, geofence_id, latitude, longitude),
            )
            return int(cursor.lastrowid)

    def get_recent_alerts(self, limit: int = 100) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self.transaction() as conn:
            rows = conn.execute(
                """
                SELECT id, source, node_id, severity, category, message,
                       created_at, acknowledged, acknowledged_at,
                       COALESCE(data_source, 'REAL') AS data_source,
                       geofence_id, latitude, longitude
                FROM alerts
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        results = [dict(r) for r in rows]
        for row in results:
            row["acknowledged"] = bool(row["acknowledged"])
        return results

    def acknowledge_alert(self, alert_id: int, ack_at: str | None = None) -> bool:
        from datetime import datetime, timezone

        ts = ack_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.transaction() as conn:
            cursor = conn.execute(
                "UPDATE alerts SET acknowledged = 1, acknowledged_at = ? WHERE id = ?",
                (ts, int(alert_id)),
            )
            return cursor.rowcount > 0

    def get_block_events(self, limit: int = 200) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self.transaction() as conn:
            rows = conn.execute(
                """
                SELECT id, block_id, action, truck_id, previous_status,
                       new_status, details, created_at
                FROM block_events
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

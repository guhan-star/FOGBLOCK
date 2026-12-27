"""Alert and warning evaluation engine for FOGBLOCK."""

from __future__ import annotations

import threading
import time
from typing import Any

from backend.config import Config
from backend.data_processor import utc_now_iso
from backend.database import DatabaseManager
from backend.models import OBSTACLE_CRITICAL_CM, OBSTACLE_WARNING_CM, TILT_CRITICAL_DEG, TILT_WARNING_DEG


class AlertManager:
    """Evaluates live telemetry and persists deduplicated alerts to SQLite."""

    def __init__(self, db: DatabaseManager, dedup_seconds: float = 20.0) -> None:
        self.db = db
        self.dedup_seconds = dedup_seconds
        self._lock = threading.RLock()
        self._last_alert_epoch: dict[tuple[str, str, str], float] = {}

    def record_external_alerts(self, alerts: list[dict[str, Any]], persist: bool = True) -> None:
        """Persist deduplicated alerts produced by block_manager or geofencing."""
        if not persist:
            return
        now = time.time()
        with self._lock:
            for a in alerts:
                key = (a.get("source", "SYSTEM"), str(a.get("node_id") or ""), a.get("category", "ALERT"))
                last = self._last_alert_epoch.get(key, 0.0)
                if now - last >= self.dedup_seconds:
                    self._last_alert_epoch[key] = now
                    self.db.insert_alert(
                        a.get("source", "SYSTEM"),
                        a.get("node_id"),
                        a.get("severity", "WARNING"),
                        a.get("category", "ALERT"),
                        a.get("message", ""),
                        a.get("created_at") or utc_now_iso(),
                    )

    def _record_alert(
        self,
        alerts: list[dict[str, Any]],
        source: str,
        node_id: str | None,
        severity: str,
        category: str,
        message: str,
        persist: bool = True,
    ) -> None:
        now_iso = utc_now_iso()
        alert_obj = {
            "source": source,
            "node_id": node_id,
            "severity": severity,
            "category": category,
            "message": message,
            "created_at": now_iso,
        }
        alerts.append(alert_obj)

        if not persist:
            return

        key = (source, str(node_id or ""), category)
        now = time.time()
        with self._lock:
            last = self._last_alert_epoch.get(key, 0.0)
            if now - last >= self.dedup_seconds:
                self._last_alert_epoch[key] = now
                self.db.insert_alert(source, node_id, severity, category, message, now_iso)

    def evaluate_truck(self, truck: dict[str, Any], persist: bool = True) -> list[dict[str, Any]]:
        alerts: list[dict[str, Any]] = []
        node_id = truck["node_id"]

        # Tilt safety logic (<15 Normal, >=15 Warning, >=30 Critical)
        tilt_st = truck.get("tilt_status", "NORMAL")
        roll = truck.get("roll")
        pitch = truck.get("pitch")
        r_str = f"{roll:.1f}°" if roll is not None else "N/A"
        p_str = f"{pitch:.1f}°" if pitch is not None else "N/A"

        if tilt_st == "CRITICAL" or truck.get("tilt_critical"):
            self._record_alert(
                alerts,
                "TRUCK",
                node_id,
                "CRITICAL",
                "TILT_CRITICAL",
                f"Truck {node_id} CRITICAL tilt (>= {TILT_CRITICAL_DEG:.0f}°): roll={r_str}, pitch={p_str}.",
                persist=persist,
            )
        elif tilt_st == "WARNING" or truck.get("tilt_warning"):
            self._record_alert(
                alerts,
                "TRUCK",
                node_id,
                "WARNING",
                "TILT_WARNING",
                f"Truck {node_id} tilt warning (>= {TILT_WARNING_DEG:.0f}°): roll={r_str}, pitch={p_str}.",
                persist=persist,
            )

        # Obstacle safety logic (>100 Normal, <=100 Warning, <=50 Critical)
        obs_st = truck.get("obstacle_status", "NORMAL")
        dist = truck.get("distance_cm")
        d_str = f"{dist:.1f} cm" if dist is not None else "N/A"

        if obs_st == "CRITICAL" or truck.get("obstacle_critical"):
            self._record_alert(
                alerts,
                "TRUCK",
                node_id,
                "CRITICAL",
                "OBSTACLE_CRITICAL",
                f"Truck {node_id} CRITICAL obstacle (<= {OBSTACLE_CRITICAL_CM:.0f} cm): {d_str}.",
                persist=persist,
            )
        elif obs_st == "WARNING" or truck.get("obstacle_warning"):
            self._record_alert(
                alerts,
                "TRUCK",
                node_id,
                "WARNING",
                "OBSTACLE_WARNING",
                f"Truck {node_id} obstacle warning (<= {OBSTACLE_WARNING_CM:.0f} cm): {d_str}.",
                persist=persist,
            )

        if not truck.get("gps_fix", False):
            self._record_alert(
                alerts,
                "TRUCK",
                node_id,
                "WARNING",
                "GPS_UNAVAILABLE",
                f"Truck {node_id} GPS NO FIX; location not plotted.",
                persist=persist,
            )

        return alerts

    def evaluate_roadside(self, node: dict[str, Any], persist: bool = True) -> list[dict[str, Any]]:
        alerts: list[dict[str, Any]] = []
        node_id = node["node_id"]
        temp = node.get("temperature_c")
        humidity = node.get("humidity_percent")

        if temp is None or humidity is None:
            self._record_alert(
                alerts,
                "ROADSIDE",
                node_id,
                "WARNING",
                "SENSOR_MISSING",
                f"Roadside {node_id} missing DHT22 reading.",
                persist=persist,
            )
        else:
            if temp >= Config.TEMP_HIGH_C:
                self._record_alert(
                    alerts, "ROADSIDE", node_id, "WARNING", "TEMP_HIGH",
                    f"Roadside {node_id} high temperature: {temp:.1f} °C.", persist=persist,
                )
            elif temp <= Config.TEMP_LOW_C:
                self._record_alert(
                    alerts, "ROADSIDE", node_id, "WARNING", "TEMP_LOW",
                    f"Roadside {node_id} low temperature: {temp:.1f} °C.", persist=persist,
                )
            if humidity >= Config.HUMIDITY_HIGH_PERCENT:
                self._record_alert(
                    alerts, "ROADSIDE", node_id, "WARNING", "HIGH_HUMIDITY_FOG_RISK",
                    f"Roadside {node_id} high humidity ({humidity:.1f}%) — potential fog.", persist=persist,
                )

        if node.get("dark") is True:
            self._record_alert(
                alerts, "ROADSIDE", node_id, "INFO", "LOW_LIGHT_CONDITION",
                f"Roadside {node_id} reports DARK conditions (white LED={'ON' if node.get('white_led') else 'OFF'}).",
                persist=False,
            )
        return alerts

    def evaluate_live_system(
        self,
        trucks: dict[str, dict[str, Any]],
        roadside: dict[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        active_alerts: list[dict[str, Any]] = []
        for node_id, truck in trucks.items():
            if not truck.get("online", False):
                self._record_alert(
                    active_alerts, "SYSTEM", node_id, "CRITICAL", "COMM_FAILURE",
                    f"Truck {node_id} is OFFLINE (last seen {truck.get('age_seconds', '?')}s ago).",
                    persist=False,
                )
            else:
                active_alerts.extend(self.evaluate_truck(truck, persist=False))

        for node_id, node in roadside.items():
            if not node.get("online", False):
                self._record_alert(
                    active_alerts, "SYSTEM", node_id, "CRITICAL", "COMM_FAILURE",
                    f"Roadside node {node_id} is OFFLINE (last seen {node.get('age_seconds', '?')}s ago).",
                    persist=False,
                )
            else:
                active_alerts.extend(self.evaluate_roadside(node, persist=False))

        return active_alerts

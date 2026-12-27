"""Overview, Live Truck Monitoring, and Roadside Environment pages."""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.components import (
    fetch_history,
    plotly_dark_layout,
    render_alert_card,
    render_empty_state,
    render_kpi_card,
    render_sensor_card,
    render_status_panel,
    status_badge,
)
from dashboard.map_view import render_map_panel


def _fmt(val: Any, unit: str = "", decimals: int = 2) -> str:
    if val is None:
        return "N/A"
    if isinstance(val, float):
        return f"{val:.{decimals}f}{unit}"
    return f"{val}{unit}"


def render_overview_page(health: dict[str, Any], data: dict[str, Any] | None) -> None:
    """Section 4: Smart-city Overview Dashboard."""
    trucks = data.get("trucks", {}) if data else {}
    roadside = data.get("roadside", {}) if data else {}
    blocks = data.get("blocks", []) if data else []
    block_summary = data.get("block_summary", {}) if data else {}
    alerts = data.get("alerts", []) if data else []

    online_trucks = sum(1 for t in trucks.values() if t.get("online"))
    online_roadside = sum(1 for r in roadside.values() if r.get("online"))
    avail_blocks = block_summary.get("available", 0)
    reserved_blocks = block_summary.get("reserved", 0)
    total_blocks = block_summary.get("total", 0)

    # Top 4 KPI Cards
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card(
            "Active Trucks",
            str(online_trucks),
            "🚚",
            f"{len(trucks)} total registered",
            "ONLINE" if online_trucks > 0 else "OFFLINE",
        )
    with k2:
        render_kpi_card(
            "Available Road Blocks",
            str(avail_blocks),
            "🛣️",
            f"Out of {total_blocks} defined 50m segments",
            "AVAILABLE" if avail_blocks > 0 else None,
        )
    with k3:
        render_kpi_card(
            "Reserved Blocks",
            str(reserved_blocks),
            "🔒",
            f"{block_summary.get('occupied', 0)} currently occupied",
            "RESERVED" if reserved_blocks > 0 else None,
        )
    with k4:
        sev = (
            "CRITICAL"
            if any(a.get("severity") == "CRITICAL" for a in alerts)
            else ("WARNING" if alerts else "NORMAL")
        )
        render_kpi_card(
            "Active Alerts",
            str(len(alerts)),
            "🚨",
            "Live system & node diagnostics",
            sev,
        )

    # Live System Overview + Recent Alerts
    col_sys, col_alerts = st.columns([1, 1])
    with col_sys:
        st.markdown("#### Live System Overview")
        s1, s2 = st.columns(2)
        with s1:
            render_sensor_card(
                "Backend Server",
                health.get("status", "UNREACHABLE"),
                f"Uptime: {health.get('uptime_seconds', 0)}s",
                badge_status=health.get("status", "UNREACHABLE"),
            )
            render_sensor_card(
                "Truck Node",
                "ONLINE" if online_trucks > 0 else "OFFLINE",
                f"{online_trucks}/{len(trucks)} active",
                badge_status="ONLINE" if online_trucks > 0 else "OFFLINE",
            )
        with s2:
            render_sensor_card(
                "Roadside Node",
                "ONLINE" if online_roadside > 0 else "OFFLINE",
                f"{online_roadside}/{len(roadside)} active",
                badge_status="ONLINE" if online_roadside > 0 else "OFFLINE",
            )
            render_sensor_card(
                "Latest Data Timestamp",
                str(data.get("server_time", "—")) if data else "Unavailable",
                f"Stale timeout: {data.get('stale_threshold_seconds', 15)}s" if data else "",
            )

    with col_alerts:
        st.markdown("#### Recent Alerts")
        if not alerts:
            render_empty_state("All Clear", "No active obstacle, tilt, GPS, or environmental alerts.", "✅")
        else:
            for alert in alerts[:4]:
                render_alert_card(alert)

    # Live GPS Overview
    st.markdown("#### Live GPS Overview")
    render_map_panel(trucks=trucks, blocks=blocks, height=420)


def render_truck_monitoring_page(trucks: dict[str, dict[str, Any]]) -> None:
    """Section 5: Live Truck Monitoring Page."""
    if not trucks:
        render_empty_state(
            "No Truck Telemetry Received",
            "Connect ESP32 #1 (Truck Node) to BSNL-GUHAN and POST JSON to /truck.",
            "🚚",
        )
        return

    node_ids = list(trucks.keys())
    selected_id = st.selectbox("Select Truck Node", options=node_ids, index=0)
    truck = trucks[selected_id]
    is_online = bool(truck.get("online", False))
    safety_status = str(truck.get("status", "UNKNOWN")).upper() if is_online else "OFFLINE"

    # Prominent Vehicle Safety Status Panel
    if not is_online:
        render_status_panel(
            "OFFLINE",
            f"Vehicle Safety Status — Truck {selected_id}",
            f"Node has not reported for {truck.get('age_seconds', '?')}s. Stale telemetry is not displayed as live.",
        )
    else:
        render_status_panel(
            safety_status,
            f"Vehicle Safety Status — Truck {selected_id}",
            f"Primary status calculated locally by Truck Node | Movement: {truck.get('movement', 'UNKNOWN')}",
        )

    col_left, col_right = st.columns([1, 1])

    with col_left:
        st.markdown("#### Truck Information")
        gps_fix = bool(truck.get("gps_fix", False))
        i1, i2 = st.columns(2)
        with i1:
            render_sensor_card("Truck Node ID", str(selected_id))
            render_sensor_card(
                "GPS Fix Status",
                "VALID" if gps_fix else "NO FIX",
                badge_status="VALID" if gps_fix else "NO FIX",
            )
            render_sensor_card(
                "Latitude",
                _fmt(truck.get("latitude"), "", 6) if (is_online and gps_fix) else "Unavailable",
            )
        with i2:
            render_sensor_card(
                "Connection Status",
                "ONLINE" if is_online else "OFFLINE",
                badge_status="ONLINE" if is_online else "OFFLINE",
            )
            render_sensor_card(
                "Speed",
                _fmt(truck.get("speed_kmph"), " km/h", 1) if is_online else "OFFLINE",
            )
            render_sensor_card(
                "Longitude",
                _fmt(truck.get("longitude"), "", 6) if (is_online and gps_fix) else "Unavailable",
            )
        render_sensor_card("Last Update Time (UTC)", str(truck.get("received_at", "—")))

    with col_right:
        st.markdown("#### Sensor Monitoring Cards")
        if not is_online:
            render_empty_state("Truck Offline", "Live sensor cards pause when node is OFFLINE.", "⏸️")
        else:
            dist = truck.get("distance_cm")
            dist_invalid = dist is None or dist < 0
            dist_display = "Unavailable / Out of Range" if dist_invalid else f"{dist:.1f} cm"
            dist_badge = None
            if not dist_invalid:
                dist_badge = "CRITICAL" if dist <= 40 else ("WARNING" if dist <= 100 else "NORMAL")

            s1, s2 = st.columns(2)
            with s1:
                render_sensor_card(
                    "Ultrasonic Distance",
                    dist_display,
                    "HC-SR04 (-1 treated as unavailable)" if dist_invalid else "HC-SR04 obstacle range",
                    badge_status=dist_badge,
                )
                render_sensor_card("Roll Angle", _fmt(truck.get("roll"), "°", 2))
                render_sensor_card(
                    "Acceleration (X, Y, Z) [g]",
                    f"{_fmt(truck.get('accel_x'), '', 2)}, {_fmt(truck.get('accel_y'), '', 2)}, {_fmt(truck.get('accel_z'), '', 2)}",
                )
            with s2:
                render_sensor_card(
                    "Dynamic Accel (Estimate)",
                    _fmt(truck.get("dynamic_accel_g"), " g", 3),
                    "Estimate only — not a verified crash detector",
                )
                render_sensor_card("Pitch Angle", _fmt(truck.get("pitch"), "°", 2))
                render_sensor_card(
                    "Gyroscope (X, Y, Z) [°/s]",
                    f"{_fmt(truck.get('gyro_x'), '', 1)}, {_fmt(truck.get('gyro_y'), '', 1)}, {_fmt(truck.get('gyro_z'), '', 1)}",
                )

    # Live-updating charts (recent 40-point window)
    st.markdown("#### Live Telemetry Charts (Recent Window)")
    hist = fetch_history("truck", limit=40)
    hist_node = [r for r in hist if str(r.get("node_id")) == str(selected_id)]
    if not hist_node:
        render_empty_state("No Historical Points Yet", "Charts will populate as truck readings arrive.", "📈")
        return

    df = pd.DataFrame(hist_node).iloc[::-1].reset_index(drop=True)
    # Treat negative ultrasonic distance (-1) as NaN so it is not plotted as negative distance
    if "distance_cm" in df.columns:
        df.loc[df["distance_cm"] < 0, "distance_cm"] = None

    ch1, ch2 = st.columns(2)
    with ch1:
        fig_spd = go.Figure()
        fig_spd.add_trace(
            go.Scatter(x=df["received_at"], y=df["speed_kmph"], mode="lines+markers", name="Speed", line=dict(color="#38bdf8", width=2))
        )
        st.plotly_chart(plotly_dark_layout(fig_spd, "Truck Speed", "km/h"), use_container_width=True)

        fig_tilt = go.Figure()
        fig_tilt.add_trace(go.Scatter(x=df["received_at"], y=df["roll"], mode="lines", name="Roll", line=dict(color="#f59e0b", width=2)))
        fig_tilt.add_trace(go.Scatter(x=df["received_at"], y=df["pitch"], mode="lines", name="Pitch", line=dict(color="#a855f7", width=2)))
        st.plotly_chart(plotly_dark_layout(fig_tilt, "Roll & Pitch Tilt", "Degrees (°)"), use_container_width=True)

    with ch2:
        fig_dist = go.Figure()
        fig_dist.add_trace(
            go.Scatter(x=df["received_at"], y=df["distance_cm"], mode="lines+markers", name="Distance", line=dict(color="#22c55e", width=2))
        )
        st.plotly_chart(plotly_dark_layout(fig_dist, "Obstacle Distance (HC-SR04)", "cm"), use_container_width=True)

        fig_acc = go.Figure()
        fig_acc.add_trace(
            go.Scatter(
                x=df["received_at"],
                y=df["dynamic_accel_g"],
                mode="lines",
                name="Dynamic Accel (Est.)",
                line=dict(color="#ef4444", width=2),
            )
        )
        st.plotly_chart(plotly_dark_layout(fig_acc, "Dynamic Acceleration (Estimate)", "g"), use_container_width=True)


def render_roadside_page(roadside: dict[str, dict[str, Any]]) -> None:
    """Section 6: Roadside Environment Page."""
    if not roadside:
        render_empty_state(
            "No Roadside Telemetry Received",
            "Connect ESP32 #2 (Roadside Node) to BSNL-GUHAN and POST JSON to /roadside.",
            "🌡️",
        )
        return

    node_ids = list(roadside.keys())
    selected_id = st.selectbox("Select Roadside Node", options=node_ids, index=0)
    node = roadside[selected_id]
    is_online = bool(node.get("online", False))

    if not is_online:
        render_status_panel(
            "OFFLINE",
            f"Roadside Node {selected_id}",
            f"No updates for {node.get('age_seconds', '?')}s. Waiting for reconnection.",
        )
        return

    dark = node.get("dark")
    ambient_label = "DARK" if dark is True else ("BRIGHT" if dark is False else "UNKNOWN")
    led_on = node.get("white_led")
    led_label = "ON" if led_on is True else ("OFF" if led_on is False else "UNKNOWN")

    # Environmental KPI Cards
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card("Temperature", _fmt(node.get("temperature_c"), " °C", 1), "🌡️", "DHT22 Sensor")
    with c2:
        hum = node.get("humidity_percent")
        hum_badge = "WARNING" if (hum is not None and hum >= 85.0) else "NORMAL"
        render_kpi_card("Humidity", _fmt(hum, " %", 1), "💧", "Fog risk >= 85%", hum_badge)
    with c3:
        render_kpi_card("Light Level", _fmt(node.get("light_percent"), " %", 1), "☀️", "Relative LDR % (no synthetic lux)")
    with c4:
        render_kpi_card("Ambient Condition", ambient_label, "🌙" if dark else "☀️", "LDR threshold state", ambient_label)

    col_ldr, col_led = st.columns([1, 1])
    with col_ldr:
        st.markdown("#### LDR Monitoring")
        l1, l2 = st.columns(2)
        with l1:
            render_sensor_card("Raw ADC Value", _fmt(node.get("light_raw"), "", 0), "ESP32 GPIO34 (0–4095)")
            render_sensor_card("Ambient Status", ambient_label, badge_status=ambient_label)
        with l2:
            render_sensor_card("Relative Light %", _fmt(node.get("light_percent"), " %", 1))
            render_sensor_card("White LED State", led_label, badge_status=led_label)

    with col_led:
        st.markdown("#### Automatic Lighting Status")
        if led_on:
            render_status_panel(
                "ON",
                "Roadside Illumination (White LED)",
                "White LED is ON due to low ambient light detected by LDR.",
            )
        else:
            render_status_panel(
                "OFF",
                "Roadside Illumination (White LED)",
                "White LED is OFF — sufficient ambient daylight detected.",
            )
        st.caption(f"Last update (UTC): `{node.get('received_at', '—')}`")

    # DHT22 Historical Charts
    st.markdown("#### DHT22 Environmental History (Recent Window)")
    hist = fetch_history("roadside", limit=40)
    hist_node = [r for r in hist if str(r.get("node_id")) == str(selected_id)]
    if not hist_node:
        render_empty_state("No Historical Roadside Data", "Charts will appear once readings are stored.", "📉")
        return

    df = pd.DataFrame(hist_node).iloc[::-1].reset_index(drop=True)
    ch1, ch2 = st.columns(2)
    with ch1:
        fig_t = go.Figure()
        fig_t.add_trace(
            go.Scatter(x=df["received_at"], y=df["temperature_c"], mode="lines+markers", name="Temp (°C)", line=dict(color="#f59e0b", width=2))
        )
        st.plotly_chart(plotly_dark_layout(fig_t, "Temperature Over Time", "°C"), use_container_width=True)

    with ch2:
        fig_h = go.Figure()
        fig_h.add_trace(
            go.Scatter(x=df["received_at"], y=df["humidity_percent"], mode="lines+markers", name="Humidity (%)", line=dict(color="#38bdf8", width=2))
        )
        st.plotly_chart(plotly_dark_layout(fig_h, "Humidity Over Time", "%"), use_container_width=True)

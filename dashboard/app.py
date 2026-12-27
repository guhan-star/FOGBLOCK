"""Main Streamlit application shell for the FOGBLOCK Command Centre."""

from __future__ import annotations

import os

import streamlit as st

from dashboard.analytics_view import (
    render_alerts_events_page,
    render_historical_analytics_page,
    render_system_settings_page,
)
from dashboard.block_view import render_block_management_page, render_reservations_page
from dashboard.components import (
    current_local_clock,
    fetch_block_events,
    fetch_health,
    fetch_live_data,
    inject_theme_css,
    render_top_navbar,
    status_badge,
)
from dashboard.map_view import render_gps_tracking_page
from dashboard.monitoring import (
    render_overview_page,
    render_roadside_page,
    render_truck_monitoring_page,
)

st.set_page_config(
    page_title="FOGBLOCK — Smart Road Safety Command Centre",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_theme_css()

if "auto_refresh" not in st.session_state:
    st.session_state["auto_refresh"] = True
if "refresh_interval" not in st.session_state:
    st.session_state["refresh_interval"] = int(os.environ.get("FOGBLOCK_REFRESH_SECONDS", "2"))

NAV_PAGES = [
    "Dashboard",
    "Live Truck Monitoring",
    "Roadside Environment",
    "GPS Tracking",
    "Block Management",
    "Reservations",
    "Alerts & Events",
    "Historical Analytics",
    "System Settings",
]

NAV_ICONS = {
    "Dashboard": "📊",
    "Live Truck Monitoring": "🚚",
    "Roadside Environment": "🌡️",
    "GPS Tracking": "🗺️",
    "Block Management": "🛣️",
    "Reservations": "🔒",
    "Alerts & Events": "🚨",
    "Historical Analytics": "📈",
    "System Settings": "⚙️",
}

with st.sidebar:
    st.markdown(
        """
        <div style="padding: 6px 4px 12px 4px; border-bottom: 1px solid #1e293b; margin-bottom: 12px;">
            <div style="font-size: 1.35rem; font-weight: 800; letter-spacing: 0.08em; color: #f8fafc;">
                🛡️ FOGBLOCK
            </div>
            <div style="font-size: 0.74rem; color: #38bdf8; letter-spacing: 0.06em; text-transform: uppercase;">
                Smart Road Safety &amp; Block Control
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    selected_page = st.radio(
        "Navigation",
        options=NAV_PAGES,
        format_func=lambda p: f"{NAV_ICONS.get(p, '')}  {p}",
        label_visibility="collapsed",
    )

    sidebar_status_placeholder = st.empty()


def _render_sidebar_footer(health: dict, data: dict | None) -> None:
    backend_st = health.get("status", "UNREACHABLE") if health else "UNREACHABLE"
    trucks = data.get("trucks", {}) if data else {}
    roadside = data.get("roadside", {}) if data else {}
    truck_online = any(t.get("online") for t in trucks.values())
    roadside_online = any(r.get("online") for r in roadside.values())

    with sidebar_status_placeholder.container():
        st.markdown("---")
        st.markdown(
            f"""
            <div style="font-size:0.78rem; color:#94a3b8; line-height:1.8;">
                <div style="display:flex;justify-content:space-between;">
                    <span>Backend Server</span>{status_badge(backend_st)}
                </div>
                <div style="display:flex;justify-content:space-between;">
                    <span>Truck Node</span>{status_badge("ONLINE" if truck_online else "OFFLINE")}
                </div>
                <div style="display:flex;justify-content:space-between;">
                    <span>Roadside Node</span>{status_badge("ONLINE" if roadside_online else "OFFLINE")}
                </div>
                <div style="margin-top:8px;font-size:0.74rem;color:#64748b;">
                    🕒 {current_local_clock()}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def _run_live_view() -> None:
    health = fetch_health()
    data = fetch_live_data() if health.get("ok") else None

    _render_sidebar_footer(health, data)
    render_top_navbar(selected_page, health, data)

    if not health.get("ok"):
        st.error(
            f"Backend server unreachable ({health.get('status', 'UNREACHABLE')}). "
            "Ensure Flask backend is running (`python -m backend.server` or `python run.py`)."
        )

    trucks = data.get("trucks", {}) if data else {}
    roadside = data.get("roadside", {}) if data else {}
    blocks = data.get("blocks", []) if data else []
    alerts = data.get("alerts", []) if data else []
    alert_history = data.get("alert_history", []) if data else []

    if selected_page == "Dashboard":
        render_overview_page(health, data)
    elif selected_page == "Live Truck Monitoring":
        render_truck_monitoring_page(trucks)
    elif selected_page == "Roadside Environment":
        render_roadside_page(roadside)
    elif selected_page == "GPS Tracking":
        render_gps_tracking_page(trucks, blocks)
    elif selected_page == "Block Management":
        render_block_management_page(blocks, trucks)
    elif selected_page == "Reservations":
        events = fetch_block_events(limit=200) if health.get("ok") else []
        render_reservations_page(blocks, trucks, events)
    elif selected_page == "Alerts & Events":
        render_alerts_events_page(alerts, alert_history)
    elif selected_page == "Historical Analytics":
        events = fetch_block_events(limit=300) if health.get("ok") else []
        render_historical_analytics_page(blocks, events, alert_history)
    elif selected_page == "System Settings":
        render_system_settings_page(health, data)


# Only auto-fragment-refresh on live monitoring pages to avoid interrupting form typing
LIVE_POLL_PAGES = {
    "Dashboard",
    "Live Truck Monitoring",
    "Roadside Environment",
    "GPS Tracking",
}

if st.session_state["auto_refresh"] and selected_page in LIVE_POLL_PAGES:
    interval = max(1, int(st.session_state["refresh_interval"]))

    @st.fragment(run_every=interval)
    def live_fragment() -> None:
        _run_live_view()

    live_fragment()
else:
    _run_live_view()

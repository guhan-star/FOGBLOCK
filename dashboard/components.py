"""FOGBLOCK Design System, reusable UI components, and backend API client."""

from __future__ import annotations

import html
import os
from datetime import datetime
from typing import Any

import plotly.graph_objects as go
import requests
import streamlit as st

API_BASE_URL = os.environ.get("FOGBLOCK_API_URL", "http://127.0.0.1:5000").rstrip("/")
API_TOKEN = os.environ.get("FOGBLOCK_API_TOKEN", "").strip()

STATUS_COLORS: dict[str, str] = {
    "ONLINE": "#22c55e",
    "OFFLINE": "#64748b",
    "UNREACHABLE": "#ef4444",
    "OK": "#22c55e",
    "DEGRADED": "#f59e0b",
    "NORMAL": "#22c55e",
    "WARNING": "#f59e0b",
    "CAUTION": "#f59e0b",
    "SLOW": "#f59e0b",
    "CRITICAL": "#ef4444",
    "DANGER": "#ef4444",
    "EMERGENCY": "#ef4444",
    "STOP": "#ef4444",
    "AVAILABLE": "#22c55e",
    "RESERVED": "#f59e0b",
    "OCCUPIED": "#38bdf8",
    "BLOCKED": "#ef4444",
    "INFO": "#38bdf8",
    "INFORMATION": "#38bdf8",
    "BRIGHT": "#f59e0b",
    "DARK": "#38bdf8",
    "ON": "#22c55e",
    "OFF": "#64748b",
    "VALID": "#22c55e",
    "NO FIX": "#f59e0b",
    "UNKNOWN": "#64748b",
}


def _headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if API_TOKEN:
        headers["X-API-Key"] = API_TOKEN
    return headers


def fetch_health(timeout: float = 2.5) -> dict[str, Any]:
    """Query Flask backend /health endpoint."""
    try:
        resp = requests.get(f"{API_BASE_URL}/health", headers=_headers(), timeout=timeout)
        if resp.status_code == 200:
            return resp.json()
        return {"ok": False, "status": f"HTTP_{resp.status_code}"}
    except requests.RequestException as exc:
        return {"ok": False, "status": "UNREACHABLE", "error": str(exc)}


def fetch_live_data(timeout: float = 3.0) -> dict[str, Any] | None:
    """Query Flask backend /data endpoint."""
    try:
        resp = requests.get(f"{API_BASE_URL}/data", headers=_headers(), timeout=timeout)
        if resp.status_code == 200:
            return resp.json()
        return None
    except requests.RequestException:
        return None


def fetch_history(kind: str, limit: int = 100, timeout: float = 3.0) -> list[dict[str, Any]]:
    """Fetch historical truck or roadside readings from Flask backend."""
    try:
        resp = requests.get(
            f"{API_BASE_URL}/history/{kind}",
            params={"limit": limit},
            headers=_headers(),
            timeout=timeout,
        )
        if resp.status_code == 200:
            return resp.json().get("readings", [])
        return []
    except requests.RequestException:
        return []


def fetch_block_events(limit: int = 200, timeout: float = 3.0) -> list[dict[str, Any]]:
    """Fetch road block reservation and status events from Flask backend."""
    try:
        resp = requests.get(
            f"{API_BASE_URL}/blocks/events",
            params={"limit": limit},
            headers=_headers(),
            timeout=timeout,
        )
        if resp.status_code == 200:
            return resp.json().get("events", [])
        return []
    except requests.RequestException:
        return []


def fetch_alerts(limit: int = 100, timeout: float = 3.0) -> list[dict[str, Any]]:
    """Fetch persisted alerts from Flask backend."""
    try:
        resp = requests.get(
            f"{API_BASE_URL}/alerts",
            params={"limit": limit},
            headers=_headers(),
            timeout=timeout,
        )
        if resp.status_code == 200:
            return resp.json().get("alerts", [])
        return []
    except requests.RequestException:
        return []


def api_request(method: str, path: str, json_body: dict[str, Any] | None = None) -> tuple[bool, dict[str, Any]]:
    """Send a mutating request to the Flask backend and return (ok, response_json)."""
    try:
        resp = requests.request(
            method=method.upper(),
            url=f"{API_BASE_URL}{path}",
            json=json_body,
            headers=_headers(),
            timeout=4.0,
        )
        data = resp.json() if resp.content else {}
        return (200 <= resp.status_code < 300), data
    except requests.RequestException as exc:
        return False, {"error": str(exc)}


def inject_theme_css() -> None:
    """Apply consistent smart-city dark navy & charcoal design system."""
    st.markdown(
        """
        <style>
        /* Base App Shell */
        .stApp {
            background-color: #080f1e;
            color: #e2e8f0;
        }
        .block-container {
            padding-top: 1.25rem;
            padding-bottom: 2rem;
            max-width: 1440px;
        }

        /* Sidebar */
        [data-testid="stSidebar"] {
            background-color: #0b1326;
            border-right: 1px solid #1e293b;
        }
        [data-testid="stSidebar"] .stRadio > div {
            gap: 0.25rem;
        }

        /* Top Navigation Bar */
        .fb-topbar {
            background-color: #0f172a;
            border: 1px solid #1e293b;
            border-radius: 12px;
            padding: 14px 20px;
            margin-bottom: 18px;
            box-shadow: 0 4px 16px rgba(0, 0, 0, 0.25);
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
        }
        .fb-breadcrumb {
            font-size: 0.76rem;
            color: #64748b;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            margin-bottom: 2px;
        }
        .fb-page-title {
            font-size: 1.45rem;
            font-weight: 700;
            color: #f8fafc;
            margin: 0;
            line-height: 1.2;
        }
        .fb-topbar-meta {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 12px;
            font-size: 0.82rem;
            color: #94a3b8;
        }

        /* Cards */
        .fb-card {
            background-color: #0f172a;
            border: 1px solid #1e293b;
            border-radius: 12px;
            padding: 16px 18px;
            margin-bottom: 12px;
            box-shadow: 0 2px 10px rgba(0, 0, 0, 0.2);
            transition: border-color 0.2s ease, transform 0.15s ease;
        }
        .fb-card:hover {
            border-color: #334155;
        }
        .fb-card-top {
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 8px;
        }
        .fb-card-label {
            font-size: 0.76rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #94a3b8;
            font-weight: 600;
        }
        .fb-card-icon {
            font-size: 1.15rem;
            opacity: 0.9;
        }
        .fb-card-value {
            font-size: 1.75rem;
            font-weight: 700;
            color: #f8fafc;
            line-height: 1.15;
        }
        .fb-card-sub {
            font-size: 0.78rem;
            color: #64748b;
            margin-top: 6px;
        }

        /* Compact Sensor Card */
        .fb-sensor {
            background-color: #111c33;
            border: 1px solid #1e293b;
            border-radius: 10px;
            padding: 12px 14px;
            margin-bottom: 10px;
        }
        .fb-sensor-label {
            font-size: 0.74rem;
            color: #94a3b8;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }
        .fb-sensor-val {
            font-size: 1.25rem;
            font-weight: 700;
            color: #f1f5f9;
            margin-top: 4px;
        }

        /* Status Pill */
        .fb-badge {
            display: inline-block;
            padding: 3px 10px;
            border-radius: 999px;
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.05em;
            color: #080f1e;
            vertical-align: middle;
        }

        /* Prominent Status Panel */
        .fb-status-panel {
            border-radius: 12px;
            padding: 16px 20px;
            margin-bottom: 14px;
            border: 1px solid #1e293b;
            background-color: #0f172a;
        }

        /* Alert Card */
        .fb-alert-card {
            background-color: #0f172a;
            border: 1px solid #1e293b;
            border-radius: 10px;
            padding: 12px 16px;
            margin-bottom: 8px;
        }

        /* Empty State */
        .fb-empty {
            background-color: #0f172a;
            border: 1px dashed #334155;
            border-radius: 12px;
            padding: 28px 20px;
            text-align: center;
            color: #94a3b8;
            margin: 8px 0;
        }

        /* Buttons */
        .stButton > button {
            border-radius: 8px;
            border: 1px solid #334155;
            font-weight: 600;
            transition: border-color 0.2s ease, background-color 0.2s ease;
        }
        .stButton > button:hover {
            border-color: #38bdf8;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def status_badge(status: str) -> str:
    """Return HTML for a colored status pill."""
    clean = str(status or "UNKNOWN").upper()
    color = STATUS_COLORS.get(clean, "#64748b")
    return f'<span class="fb-badge" style="background-color:{color};">{html.escape(clean)}</span>'


def render_top_navbar(
    page_title: str,
    health: dict[str, Any],
    data: dict[str, Any] | None,
) -> None:
    """Render the top command-centre navigation bar."""
    sys_ok = bool(health.get("ok"))
    sys_label = "LIVE" if sys_ok else "BACKEND OFFLINE"
    sys_color = "#22c55e" if sys_ok else "#ef4444"

    last_update = data.get("server_time", "—") if data else "Unavailable"
    alerts_count = len(data.get("alerts", [])) if data else 0
    notif_color = "#ef4444" if alerts_count > 0 else "#38bdf8"

    col_nav, col_btn = st.columns([6, 1])
    with col_nav:
        st.markdown(
            f"""
            <div class="fb-topbar">
                <div>
                    <div class="fb-breadcrumb">FogBlock Command Centre / {html.escape(page_title)}</div>
                    <div class="fb-page-title">{html.escape(page_title)}</div>
                </div>
                <div class="fb-topbar-meta">
                    <span><span style="color:{sys_color};">●</span> <b>{sys_label}</b></span>
                    <span>Updated: <code>{html.escape(str(last_update))}</code></span>
                    <span style="background:#1e293b;padding:4px 10px;border-radius:999px;color:{notif_color};font-weight:600;">
                        🔔 {alerts_count} Active Alerts
                    </span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col_btn:
        st.write("")
        if st.button("↻ Refresh", use_container_width=True, help="Fetch latest telemetry immediately"):
            st.rerun()


def render_kpi_card(
    title: str,
    value: str,
    icon: str = "📊",
    subtitle: str = "",
    badge_status: str | None = None,
) -> None:
    """Render a modern smart-city KPI card."""
    badge_html = status_badge(badge_status) if badge_status else ""
    sub_html = f'<div class="fb-card-sub">{html.escape(subtitle)}</div>' if subtitle else ""
    st.markdown(
        f"""
        <div class="fb-card">
            <div class="fb-card-top">
                <span class="fb-card-label">{html.escape(title)}</span>
                <span class="fb-card-icon">{icon}</span>
            </div>
            <div class="fb-card-value">{html.escape(str(value))} {badge_html}</div>
            {sub_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_sensor_card(label: str, value: str, note: str = "", badge_status: str | None = None) -> None:
    """Render a compact sensor readout card."""
    badge_html = f" {status_badge(badge_status)}" if badge_status else ""
    note_html = f'<div style="font-size:0.72rem;color:#64748b;margin-top:4px;">{html.escape(note)}</div>' if note else ""
    st.markdown(
        f"""
        <div class="fb-sensor">
            <div class="fb-sensor-label">{html.escape(label)}</div>
            <div class="fb-sensor-val">{html.escape(str(value))}{badge_html}</div>
            {note_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_status_panel(status: str, title: str, subtitle: str) -> None:
    """Render a prominent status banner (NORMAL=Green, WARNING=Amber, CRITICAL=Red, OFFLINE=Grey)."""
    clean = str(status or "UNKNOWN").upper()
    color = STATUS_COLORS.get(clean, "#64748b")
    st.markdown(
        f"""
        <div class="fb-status-panel" style="border-left: 5px solid {color};">
            <div style="display:flex;align-items:center;justify-content:space-between;">
                <div>
                    <div style="font-size:0.76rem;color:#94a3b8;text-transform:uppercase;letter-spacing:0.06em;">
                        {html.escape(title)}
                    </div>
                    <div style="font-size:1.35rem;font-weight:700;color:{color};margin-top:2px;">
                        {html.escape(clean)}
                    </div>
                    <div style="font-size:0.84rem;color:#cbd5e1;margin-top:4px;">
                        {html.escape(subtitle)}
                    </div>
                </div>
                <div>{status_badge(clean)}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_alert_card(alert: dict[str, Any]) -> None:
    """Render a single structured alert card."""
    sev = str(alert.get("severity", "INFO")).upper()
    color = STATUS_COLORS.get(sev, "#38bdf8")
    source = alert.get("source", "SYSTEM")
    node_id = alert.get("node_id") or "—"
    cat = alert.get("category", "ALERT")
    msg = alert.get("message", "")
    ts = alert.get("created_at", "—")

    st.markdown(
        f"""
        <div class="fb-alert-card" style="border-left: 4px solid {color};">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
                <div>{status_badge(sev)} &nbsp; <b style="color:#f1f5f9;">{html.escape(str(cat))}</b>
                <span style="color:#64748b;font-size:0.8rem;"> · {html.escape(str(source))} ({html.escape(str(node_id))})</span></div>
                <span style="color:#64748b;font-size:0.76rem;">{html.escape(str(ts))}</span>
            </div>
            <div style="color:#cbd5e1;font-size:0.88rem;">{html.escape(str(msg))}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_empty_state(title: str, message: str, icon: str = "📡") -> None:
    """Render a clean empty state container."""
    st.markdown(
        f"""
        <div class="fb-empty">
            <div style="font-size:1.8rem;margin-bottom:6px;">{icon}</div>
            <div style="font-size:1rem;font-weight:600;color:#e2e8f0;margin-bottom:4px;">{html.escape(title)}</div>
            <div style="font-size:0.86rem;color:#94a3b8;">{html.escape(message)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def plotly_dark_layout(fig: go.Figure, title: str, y_title: str = "", height: int = 270) -> go.Figure:
    """Apply consistent dark navy styling to Plotly figures."""
    fig.update_layout(
        title=dict(text=title, font=dict(size=13, color="#e2e8f0"), x=0.01),
        height=height,
        margin=dict(l=42, r=16, t=38, b=32),
        paper_bgcolor="rgba(15, 23, 42, 0.0)",
        plot_bgcolor="rgba(15, 23, 42, 0.65)",
        font=dict(color="#94a3b8", size=11),
        xaxis=dict(gridcolor="#1e293b", showgrid=True, zeroline=False),
        yaxis=dict(title=y_title, gridcolor="#1e293b", showgrid=True, zeroline=False),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    return fig


def current_local_clock() -> str:
    """Return formatted local date & time for the sidebar footer."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

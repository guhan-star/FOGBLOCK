"""Alerts & Events Centre, Historical Analytics, and System Settings pages."""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from dashboard.components import (
    API_BASE_URL,
    API_TOKEN,
    api_request,
    fetch_health,
    fetch_history,
    plotly_dark_layout,
    render_alert_card,
    render_empty_state,
    render_kpi_card,
    render_sensor_card,
    status_badge,
)


def render_alerts_events_page(
    live_alerts: list[dict[str, Any]],
    alert_history: list[dict[str, Any]],
) -> None:
    """Section 10: Dedicated Alerts and Events Centre."""
    st.markdown("#### Live Active Alerts")
    if not live_alerts:
        render_empty_state("No Active Live Alerts", "All connected nodes and checks are currently normal.", "✅")
    else:
        for alert in live_alerts:
            render_alert_card(alert)

    st.divider()
    st.markdown("#### Alert & Event Log (SQLite)")

    if not alert_history:
        render_empty_state("No Persisted Alerts", "Historical alerts will appear here when triggered.", "🔔")
        return

    df = pd.DataFrame(alert_history)
    df["date_only"] = pd.to_datetime(df["created_at"], errors="coerce").dt.date

    f1, f2, f3, f4 = st.columns(4)
    with f1:
        sev_opts = ["ALL"] + sorted(df["severity"].dropna().unique().tolist())
        sel_sev = st.selectbox("Severity", options=sev_opts)
    with f2:
        cat_opts = ["ALL"] + sorted(df["category"].dropna().unique().tolist())
        sel_cat = st.selectbox("Alert Type", options=cat_opts)
    with f3:
        src_opts = ["ALL"] + sorted(df["source"].dropna().unique().tolist())
        sel_src = st.selectbox("Source Node", options=src_opts)
    with f4:
        use_date = st.checkbox("Filter by Date", value=False)
        sel_date = st.date_input("Date", value=date.today()) if use_date else None

    filtered = df.copy()
    if sel_sev != "ALL":
        filtered = filtered[filtered["severity"] == sel_sev]
    if sel_cat != "ALL":
        filtered = filtered[filtered["category"] == sel_cat]
    if sel_src != "ALL":
        filtered = filtered[filtered["source"] == sel_src]
    if use_date and sel_date is not None:
        filtered = filtered[filtered["date_only"] == sel_date]

    if filtered.empty:
        render_empty_state("No Matching Alerts", "Adjust filters to view persisted alerts.", "🔍")
        return

    for _, row in filtered.head(30).iterrows():
        c_msg, c_ack = st.columns([5, 1])
        with c_msg:
            ack_label = "ACKNOWLEDGED" if row.get("acknowledged") else "UNACKNOWLEDGED"
            st.markdown(
                f"{status_badge(row['severity'])} &nbsp; **{row['category']}** "
                f"· `{row['source']}` (`{row.get('node_id') or '—'}`) · "
                f"<span style='color:#64748b;font-size:0.8rem;'>{row['created_at']} · {ack_label}</span><br>"
                f"<span style='color:#cbd5e1;font-size:0.88rem;'>{row['message']}</span>",
                unsafe_allow_html=True,
            )
        with c_ack:
            if not row.get("acknowledged"):
                if st.button("Acknowledge", key=f"ack_{row['id']}", use_container_width=True):
                    ok, resp = api_request("POST", f"/alerts/{int(row['id'])}/ack")
                    if ok:
                        st.rerun()
                    else:
                        st.error(resp.get("error", "Acknowledge failed."))


def render_historical_analytics_page(
    blocks: list[dict[str, Any]],
    events: list[dict[str, Any]],
    alert_history: list[dict[str, Any]],
) -> None:
    """Section 11: Historical Analytics using real SQLite database records only."""
    truck_hist = fetch_history("truck", limit=500)
    road_hist = fetch_history("roadside", limit=500)

    c_d1, c_d2 = st.columns(2)
    with c_d1:
        start_date = st.date_input("From Date", value=date.today())
    with c_d2:
        end_date = st.date_input("To Date", value=date.today())

    def _filter_dates(records: list[dict[str, Any]], col: str = "received_at") -> pd.DataFrame:
        if not records:
            return pd.DataFrame()
        df = pd.DataFrame(records)
        df["_dt"] = pd.to_datetime(df[col], errors="coerce")
        df["_d"] = df["_dt"].dt.date
        mask = (df["_d"] >= start_date) & (df["_d"] <= end_date)
        return df[mask].sort_values("_dt")

    df_t = _filter_dates(truck_hist, "received_at")
    df_r = _filter_dates(road_hist, "received_at")

    st.markdown("#### Truck Telemetry Analytics")
    if df_t.empty:
        render_empty_state("No Truck History in Date Range", "Adjust date range or wait for truck telemetry.", "🚚")
    else:
        df_t.loc[df_t["distance_cm"] < 0, "distance_cm"] = None
        tc1, tc2 = st.columns(2)
        with tc1:
            fig_s = go.Figure()
            fig_s.add_trace(go.Scatter(x=df_t["received_at"], y=df_t["speed_kmph"], mode="lines", name="Speed", line=dict(color="#38bdf8", width=2)))
            st.plotly_chart(plotly_dark_layout(fig_s, "Truck Speed Over Time", "km/h"), use_container_width=True)
        with tc2:
            fig_d = go.Figure()
            fig_d.add_trace(go.Scatter(x=df_t["received_at"], y=df_t["distance_cm"], mode="lines", name="Distance", line=dict(color="#22c55e", width=2)))
            st.plotly_chart(plotly_dark_layout(fig_d, "Obstacle Distance Over Time", "cm"), use_container_width=True)

    st.markdown("#### Roadside Environmental Analytics")
    if df_r.empty:
        render_empty_state("No Roadside History in Date Range", "Adjust date range or wait for roadside telemetry.", "🌡️")
    else:
        rc1, rc2, rc3 = st.columns(3)
        with rc1:
            fig_temp = go.Figure()
            fig_temp.add_trace(go.Scatter(x=df_r["received_at"], y=df_r["temperature_c"], mode="lines", name="Temp", line=dict(color="#f59e0b", width=2)))
            st.plotly_chart(plotly_dark_layout(fig_temp, "Temperature Over Time", "°C"), use_container_width=True)
        with rc2:
            fig_hum = go.Figure()
            fig_hum.add_trace(go.Scatter(x=df_r["received_at"], y=df_r["humidity_percent"], mode="lines", name="Humidity", line=dict(color="#38bdf8", width=2)))
            st.plotly_chart(plotly_dark_layout(fig_hum, "Humidity Over Time", "%"), use_container_width=True)
        with rc3:
            fig_light = go.Figure()
            fig_light.add_trace(go.Scatter(x=df_r["received_at"], y=df_r["light_percent"], mode="lines", name="Light %", line=dict(color="#a855f7", width=2)))
            st.plotly_chart(plotly_dark_layout(fig_light, "Light Level Over Time", "%"), use_container_width=True)

    st.markdown("#### Block Occupancy & Alert Statistics")
    bc1, bc2, bc3 = st.columns(3)

    with bc1:
        res_events = [e for e in events if e.get("action") == "RESERVE"]
        if res_events:
            df_res = pd.DataFrame(res_events)
            counts = df_res["block_id"].value_counts().reset_index()
            counts.columns = ["block_id", "reservations"]
            fig_res = px.bar(counts, x="block_id", y="reservations", color_discrete_sequence=["#38bdf8"])
            st.plotly_chart(plotly_dark_layout(fig_res, "Reservations per Block", "Count"), use_container_width=True)
        else:
            render_empty_state("No Reservations", "No reservation events logged yet.", "🔒")

    with bc2:
        if blocks:
            df_b = pd.DataFrame(blocks)
            st_counts = df_b["status"].value_counts().reset_index()
            st_counts.columns = ["status", "count"]
            fig_occ = px.bar(st_counts, x="status", y="count", color_discrete_sequence=["#22c55e"])
            st.plotly_chart(plotly_dark_layout(fig_occ, "Current Block Status Distribution", "Blocks"), use_container_width=True)
        else:
            render_empty_state("No Blocks", "Define road blocks to see occupancy stats.", "🛣️")

    with bc3:
        if alert_history:
            df_a = pd.DataFrame(alert_history)
            a_counts = df_a["severity"].value_counts().reset_index()
            a_counts.columns = ["severity", "count"]
            fig_al = px.bar(a_counts, x="severity", y="count", color_discrete_sequence=["#ef4444"])
            st.plotly_chart(plotly_dark_layout(fig_al, "Alert Frequency by Severity", "Alerts"), use_container_width=True)
        else:
            render_empty_state("No Alerts", "No historical alerts recorded.", "🚨")


def render_system_settings_page(health: dict[str, Any], data: dict[str, Any] | None) -> None:
    """System Settings & Diagnostics Page."""
    st.markdown("#### Live Refresh & Polling")
    c1, c2 = st.columns(2)
    with c1:
        st.session_state["auto_refresh"] = st.toggle(
            "Enable Auto-Refresh",
            value=st.session_state.get("auto_refresh", True),
        )
    with c2:
        st.session_state["refresh_interval"] = st.slider(
            "Auto-Refresh Interval (seconds)",
            min_value=1,
            max_value=30,
            value=int(st.session_state.get("refresh_interval", 2)),
        )

    st.divider()
    st.markdown("#### Backend Connection & Configuration")
    s1, s2, s3, s4 = st.columns(4)
    with s1:
        render_kpi_card("Backend URL", API_BASE_URL, "🌐")
    with s2:
        render_kpi_card("Backend Status", health.get("status", "UNREACHABLE"), "🖥️", badge_status=health.get("status", "UNREACHABLE"))
    with s3:
        render_sensor_card("Stale Timeout", f"{health.get('stale_threshold_seconds', 15)} s")
    with s4:
        render_sensor_card("API Token Auth", "ENABLED" if API_TOKEN or health.get("auth_enabled") else "DISABLED")

    if st.button("Test Backend Connectivity (/health)", use_container_width=False):
        res = fetch_health(timeout=3.0)
        if res.get("ok"):
            st.success(f"Connected: {res}")
        else:
            st.error(f"Connection failed: {res}")

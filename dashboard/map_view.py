"""Interactive Folium GPS Map & Dedicated GPS Tracking Page for FOGBLOCK."""

from __future__ import annotations

from typing import Any

import folium
import streamlit as st
from streamlit_folium import st_folium

from dashboard.components import render_empty_state, render_kpi_card, render_sensor_card

BLOCK_MAP_COLORS: dict[str, str] = {
    "AVAILABLE": "#22c55e",
    "RESERVED": "#f59e0b",
    "OCCUPIED": "#38bdf8",
    "WARNING": "#eab308",
    "BLOCKED": "#ef4444",
}

TRUCK_MAP_COLORS: dict[str, str] = {
    "NORMAL": "green",
    "WARNING": "orange",
    "CAUTION": "orange",
    "CRITICAL": "red",
    "DANGER": "red",
    "EMERGENCY": "red",
    "STOP": "red",
}


def _valid_coord(lat: Any, lon: Any) -> bool:
    if lat is None or lon is None:
        return False
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except (TypeError, ValueError):
        return False
    if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0):
        return False
    if abs(lat_f) < 1e-6 and abs(lon_f) < 1e-6:
        return False
    return True


def build_fogblock_map(
    trucks: dict[str, dict[str, Any]],
    blocks: list[dict[str, Any]],
    zoom_override: int | None = None,
    tile_style: str = "CartoDB dark_matter",
    show_boundaries: bool = True,
) -> tuple[folium.Map, list[dict[str, Any]]]:
    """Build a Folium map with layer controls, valid-GPS trucks, and 50m road blocks."""
    points: list[tuple[float, float]] = []
    valid_trucks: list[dict[str, Any]] = []

    for truck in trucks.values():
        if truck.get("online") and truck.get("gps_fix") and _valid_coord(truck.get("latitude"), truck.get("longitude")):
            valid_trucks.append(truck)
            points.append((float(truck["latitude"]), float(truck["longitude"])))

    for blk in blocks:
        if _valid_coord(blk.get("start_lat"), blk.get("start_lon")):
            points.append((float(blk["start_lat"]), float(blk["start_lon"])))
        if _valid_coord(blk.get("end_lat"), blk.get("end_lon")):
            points.append((float(blk["end_lat"]), float(blk["end_lon"])))

    if points:
        center_lat = sum(p[0] for p in points) / len(points)
        center_lon = sum(p[1] for p in points) / len(points)
        zoom = zoom_override if zoom_override is not None else 16
    else:
        center_lat, center_lon = 20.0, 78.0
        zoom = zoom_override if zoom_override is not None else 5

    fmap = folium.Map(location=[center_lat, center_lon], zoom_start=zoom, tiles=tile_style)

    blocks_layer = folium.FeatureGroup(name="Road Blocks (50m Segments)", show=True)
    boundaries_layer = folium.FeatureGroup(name="Block Start/End Markers", show=show_boundaries)
    trucks_layer = folium.FeatureGroup(name="Active Trucks (Valid GPS)", show=True)

    for blk in blocks:
        s_lat, s_lon = float(blk["start_lat"]), float(blk["start_lon"])
        e_lat, e_lon = float(blk["end_lat"]), float(blk["end_lon"])
        mid_lat = (s_lat + e_lat) / 2.0
        mid_lon = (s_lon + e_lon) / 2.0
        status = str(blk.get("status", "AVAILABLE")).upper()
        color = BLOCK_MAP_COLORS.get(status, "#94a3b8")

        popup_html = (
            f"<b>Block ID:</b> {blk['block_id']}<br>"
            f"<b>Name:</b> {blk['name']}<br>"
            f"<b>Status:</b> {status}<br>"
            f"<b>Length:</b> {blk.get('length_m', 50.0)} m<br>"
            f"<b>Reserved By:</b> {blk.get('reserved_by') or '—'}<br>"
            f"<b>Occupied By:</b> {blk.get('occupied_by') or '—'}<br>"
            f"<b>Reserved At:</b> {blk.get('reserved_at') or '—'}<br>"
            f"<b>Notes:</b> {blk.get('notes') or '—'}"
        )

        folium.PolyLine(
            locations=[[s_lat, s_lon], [e_lat, e_lon]],
            color=color,
            weight=8,
            opacity=0.92,
            tooltip=f"{blk['block_id']} ({status})",
            popup=folium.Popup(popup_html, max_width=290),
        ).add_to(blocks_layer)

        folium.CircleMarker(
            location=[mid_lat, mid_lon],
            radius=7,
            color=color,
            fill=True,
            fill_color=color,
            fill_opacity=0.95,
            tooltip=f"Block {blk['block_id']} — {status}",
            popup=folium.Popup(popup_html, max_width=290),
        ).add_to(blocks_layer)

        if show_boundaries:
            folium.CircleMarker(
                location=[s_lat, s_lon],
                radius=4,
                color="#e2e8f0",
                fill=True,
                fill_color=color,
                fill_opacity=0.9,
                tooltip=f"{blk['block_id']} Start",
            ).add_to(boundaries_layer)
            folium.CircleMarker(
                location=[e_lat, e_lon],
                radius=4,
                color="#e2e8f0",
                fill=True,
                fill_color=color,
                fill_opacity=0.9,
                tooltip=f"{blk['block_id']} End",
            ).add_to(boundaries_layer)

    for truck in valid_trucks:
        lat = float(truck["latitude"])
        lon = float(truck["longitude"])
        t_status = str(truck.get("status", "UNKNOWN")).upper()
        marker_color = TRUCK_MAP_COLORS.get(t_status, "blue")
        dist = truck.get("distance_cm")
        dist_str = f"{dist:.1f} cm" if (dist is not None and dist >= 0) else "Unavailable"
        speed = truck.get("speed_kmph")
        speed_str = f"{speed:.1f} km/h" if speed is not None else "N/A"

        popup_html = (
            f"<b>Truck ID:</b> {truck['node_id']}<br>"
            f"<b>Safety Status:</b> {t_status}<br>"
            f"<b>Movement:</b> {truck.get('movement', 'UNKNOWN')}<br>"
            f"<b>Speed:</b> {speed_str}<br>"
            f"<b>Obstacle Dist:</b> {dist_str}<br>"
            f"<b>Coords:</b> {lat:.6f}, {lon:.6f}<br>"
            f"<b>Last Valid Update:</b> {truck.get('received_at', '—')}"
        )

        folium.Marker(
            location=[lat, lon],
            tooltip=f"Truck {truck['node_id']} ({t_status})",
            popup=folium.Popup(popup_html, max_width=290),
            icon=folium.Icon(color=marker_color, icon="truck", prefix="fa"),
        ).add_to(trucks_layer)

    blocks_layer.add_to(fmap)
    boundaries_layer.add_to(fmap)
    trucks_layer.add_to(fmap)
    folium.LayerControl(collapsed=False).add_to(fmap)

    return fmap, valid_trucks


def render_map_panel(
    trucks: dict[str, dict[str, Any]],
    blocks: list[dict[str, Any]],
    height: int = 440,
    zoom_override: int | None = None,
    tile_style: str = "CartoDB dark_matter",
    show_boundaries: bool = True,
) -> list[dict[str, Any]]:
    """Render the reusable Folium map panel and legend."""
    fmap, valid_trucks = build_fogblock_map(
        trucks=trucks,
        blocks=blocks,
        zoom_override=zoom_override,
        tile_style=tile_style,
        show_boundaries=show_boundaries,
    )

    c1, c2 = st.columns([2, 3])
    with c1:
        st.caption(f"Plotted Trucks (Valid GPS): **{len(valid_trucks)}** | Road Blocks: **{len(blocks)}**")
    with c2:
        st.caption("Legend: 🟢 AVAILABLE · 🟠 RESERVED · 🔵 OCCUPIED · 🟡 WARNING · 🔴 BLOCKED")

    st_folium(fmap, width=None, height=height, returned_objects=[])
    return valid_trucks


def render_gps_tracking_page(
    trucks: dict[str, dict[str, Any]],
    blocks: list[dict[str, Any]],
) -> None:
    """Section 7: Dedicated GPS Tracking page with zoom/layer controls and fix telemetry."""
    ctrl1, ctrl2, ctrl3 = st.columns([2, 2, 1])
    with ctrl1:
        tile_style = st.selectbox(
            "Map Base Layer",
            options=["CartoDB dark_matter", "OpenStreetMap", "CartoDB positron"],
            index=0,
        )
    with ctrl2:
        zoom_level = st.slider("Map Zoom Level", min_value=3, max_value=19, value=16)
    with ctrl3:
        st.write("")
        show_boundaries = st.checkbox("Block Boundaries", value=True)

    valid_trucks = render_map_panel(
        trucks=trucks,
        blocks=blocks,
        height=540,
        zoom_override=zoom_level,
        tile_style=tile_style,
        show_boundaries=show_boundaries,
    )

    st.markdown("### Active GPS Fix Details")
    if not trucks:
        render_empty_state(
            "No Truck Telemetry",
            "Waiting for ESP32 Truck Node to send POST /truck.",
        )
        return

    for node_id, truck in trucks.items():
        if not truck.get("online"):
            st.warning(f"Truck `{node_id}` is OFFLINE (last seen {truck.get('age_seconds', '?')}s ago).")
            continue
        if not truck.get("gps_fix") or not _valid_coord(truck.get("latitude"), truck.get("longitude")):
            st.info(
                f"Truck `{node_id}` is ONLINE, but GPS fix is currently unavailable. "
                "Coordinates (0, 0) are never plotted."
            )
            continue

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            render_kpi_card("Truck Node ID", str(node_id), "🚚", badge_status=truck.get("status"))
        with c2:
            render_sensor_card(
                "GPS Coordinates",
                f"{float(truck['latitude']):.6f}, {float(truck['longitude']):.6f}",
                "Valid NEO-6M Fix",
            )
        with c3:
            spd = truck.get("speed_kmph")
            render_sensor_card("Current Speed", f"{spd:.1f} km/h" if spd is not None else "N/A")
        with c4:
            render_sensor_card("Last Valid GPS Update", str(truck.get("received_at", "—")))

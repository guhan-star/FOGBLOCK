"""Block Management and Reservation Management pages for FOGBLOCK."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from dashboard.components import api_request, render_empty_state, render_kpi_card, status_badge


def render_block_management_page(
    blocks: list[dict[str, Any]],
    trucks: dict[str, dict[str, Any]],
) -> None:
    """Section 8: Road Block Management Page (50 m segments)."""
    search_q = st.text_input("Search Road Blocks", placeholder="Filter by Block ID, Name, Status, or Truck ID...")

    filtered = blocks
    if search_q.strip():
        q = search_q.strip().lower()
        filtered = [
            b
            for b in blocks
            if q in str(b.get("block_id", "")).lower()
            or q in str(b.get("name", "")).lower()
            or q in str(b.get("status", "")).lower()
            or q in str(b.get("reserved_by", "") or "").lower()
            or q in str(b.get("occupied_by", "") or "").lower()
        ]

    view_mode = st.radio("Display Mode", ["Cards", "Table"], horizontal=True)

    if not filtered:
        render_empty_state(
            "No Road Blocks Found",
            "Define a 50-metre road block below using real GPS coordinates.",
            "🛣️",
        )
    elif view_mode == "Table":
        df = pd.DataFrame(filtered)[
            [
                "block_id",
                "name",
                "status",
                "length_m",
                "start_lat",
                "start_lon",
                "end_lat",
                "end_lon",
                "reserved_by",
                "occupied_by",
                "reserved_at",
                "updated_at",
            ]
        ]
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        cols = st.columns(2)
        for idx, blk in enumerate(filtered):
            with cols[idx % 2]:
                holder = blk.get("occupied_by") or blk.get("reserved_by") or "None"
                st.markdown(
                    f"""
                    <div class="fb-card">
                        <div class="fb-card-top">
                            <span style="font-weight:700;font-size:1.05rem;color:#f8fafc;">
                                {blk['block_id']} — {blk['name']}
                            </span>
                            {status_badge(blk['status'])}
                        </div>
                        <div style="font-size:0.82rem;color:#94a3b8;line-height:1.55;">
                            <b>Length:</b> {blk.get('length_m', 50.0)} m &nbsp;|&nbsp;
                            <b>Associated Truck:</b> <code>{holder}</code><br>
                            <b>Start GPS:</b> <code>{blk['start_lat']:.6f}, {blk['start_lon']:.6f}</code><br>
                            <b>End GPS:</b> <code>{blk['end_lat']:.6f}, {blk['end_lon']:.6f}</code><br>
                            <b>Reserved At:</b> {blk.get('reserved_at') or '—'}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    st.divider()
    tab_create, tab_edit, tab_actions = st.tabs(["Create Road Block", "Edit Road Block", "Block Actions & Status"])

    with tab_create:
        with st.form("create_block_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                block_id = st.text_input("Block ID *", placeholder="e.g. BLK-01")
                start_lat = st.number_input("Start Latitude *", value=0.0, format="%.6f")
                end_lat = st.number_input("End Latitude *", value=0.0, format="%.6f")
            with c2:
                name = st.text_input("Segment Name *", placeholder="e.g. Hairpin Bend North")
                start_lon = st.number_input("Start Longitude *", value=0.0, format="%.6f")
                end_lon = st.number_input("End Longitude *", value=0.0, format="%.6f")
            c3, c4 = st.columns([1, 2])
            with c3:
                length_m = st.number_input("Segment Length (m)", min_value=1.0, value=50.0, step=5.0)
            with c4:
                notes = st.text_input("Notes (optional)", placeholder="Visibility or terrain notes")

            if st.form_submit_button("Create Road Block", use_container_width=True):
                ok, resp = api_request(
                    "POST",
                    "/blocks",
                    {
                        "block_id": block_id,
                        "name": name or block_id,
                        "start_lat": start_lat,
                        "start_lon": start_lon,
                        "end_lat": end_lat,
                        "end_lon": end_lon,
                        "length_m": length_m,
                        "notes": notes,
                    },
                )
                if ok:
                    st.success(f"Created road block '{block_id}'.")
                    st.rerun()
                else:
                    st.error(resp.get("error", "Failed to create road block."))

    with tab_edit:
        if not blocks:
            st.info("Create a road block first to edit its properties.")
        else:
            edit_id = st.selectbox("Select Block to Edit", options=[b["block_id"] for b in blocks], key="edit_blk_sel")
            cur = next(b for b in blocks if b["block_id"] == edit_id)
            with st.form("edit_block_form"):
                ec1, ec2 = st.columns(2)
                with ec1:
                    e_name = st.text_input("Segment Name", value=cur["name"])
                    e_slat = st.number_input("Start Latitude", value=float(cur["start_lat"]), format="%.6f")
                    e_elat = st.number_input("End Latitude", value=float(cur["end_lat"]), format="%.6f")
                with ec2:
                    e_len = st.number_input("Length (m)", min_value=1.0, value=float(cur["length_m"]), step=5.0)
                    e_slon = st.number_input("Start Longitude", value=float(cur["start_lon"]), format="%.6f")
                    e_elon = st.number_input("End Longitude", value=float(cur["end_lon"]), format="%.6f")
                e_notes = st.text_input("Notes", value=cur.get("notes") or "")
                if st.form_submit_button("Save Block Changes", use_container_width=True):
                    ok, resp = api_request(
                        "PUT",
                        f"/blocks/{edit_id}",
                        {
                            "name": e_name,
                            "start_lat": e_slat,
                            "start_lon": e_slon,
                            "end_lat": e_elat,
                            "end_lon": e_elon,
                            "length_m": e_len,
                            "notes": e_notes,
                        },
                    )
                    if ok:
                        st.success(f"Updated block '{edit_id}'.")
                        st.rerun()
                    else:
                        st.error(resp.get("error", "Failed to update block."))

    with tab_actions:
        if not blocks:
            st.info("No blocks available to manage.")
        else:
            sel_id = st.selectbox("Select Road Block", options=[b["block_id"] for b in blocks], key="act_blk_sel")
            known_trucks = list(trucks.keys())
            truck_id = st.text_input(
                "Truck ID",
                value=known_trucks[0] if known_trucks else "",
                placeholder="Enter Truck node_id",
                key="act_truck_id",
            )
            confirm_action = st.checkbox("Confirm state-changing action (Release / Block / Delete)", value=False)

            b1, b2, b3, b4 = st.columns(4)
            with b1:
                if st.button("Reserve Block", use_container_width=True):
                    ok, resp = api_request("POST", f"/blocks/{sel_id}/reserve", {"truck_id": truck_id})
                    if ok:
                        st.success(f"Reserved {sel_id} for {truck_id}.")
                        st.rerun()
                    else:
                        st.error(resp.get("error", "Reservation conflict or error."))
            with b2:
                if st.button("Mark Occupied", use_container_width=True):
                    ok, resp = api_request("POST", f"/blocks/{sel_id}/occupy", {"truck_id": truck_id})
                    if ok:
                        st.success(f"Marked {sel_id} OCCUPIED by {truck_id}.")
                        st.rerun()
                    else:
                        st.error(resp.get("error", "Cannot mark occupied."))
            with b3:
                if st.button("Release / Available", use_container_width=True):
                    if not confirm_action:
                        st.warning("Check 'Confirm state-changing action' first.")
                    else:
                        ok, resp = api_request("POST", f"/blocks/{sel_id}/release", {"force": True})
                        if ok:
                            st.success(f"Released {sel_id} to AVAILABLE.")
                            st.rerun()
                        else:
                            st.error(resp.get("error", "Release failed."))
            with b4:
                if st.button("Delete Block", use_container_width=True):
                    if not confirm_action:
                        st.warning("Check 'Confirm state-changing action' first.")
                    else:
                        ok, resp = api_request("DELETE", f"/blocks/{sel_id}")
                        if ok:
                            st.success(f"Deleted {sel_id}.")
                            st.rerun()
                        else:
                            st.error(resp.get("error", "Delete failed."))

            s1, s2 = st.columns([2, 1])
            with s1:
                override_status = st.selectbox(
                    "Set Administrative Status",
                    options=["AVAILABLE", "WARNING", "BLOCKED"],
                )
            with s2:
                st.write("")
                st.write("")
                if st.button("Apply Status", use_container_width=True):
                    if override_status == "BLOCKED" and not confirm_action:
                        st.warning("Check 'Confirm state-changing action' to mark a block BLOCKED.")
                    else:
                        ok, resp = api_request("PATCH", f"/blocks/{sel_id}/status", {"status": override_status})
                        if ok:
                            st.success(f"{sel_id} updated to {override_status}.")
                            st.rerun()
                        else:
                            st.error(resp.get("error", "Status update failed."))


def _build_reservation_records(events: list[dict[str, Any]], blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pair RESERVE/OCCUPY and RELEASE events into reservation history records."""
    ordered = list(reversed(events))
    active_map: dict[str, dict[str, Any]] = {}
    records: list[dict[str, Any]] = []

    for ev in ordered:
        action = ev.get("action")
        bid = ev.get("block_id")
        if action in ("RESERVE", "OCCUPY"):
            if bid not in active_map:
                rec = {
                    "reservation_id": f"RES-{ev['id']}",
                    "block_id": bid,
                    "truck_id": ev.get("truck_id") or "—",
                    "start_time": ev.get("created_at"),
                    "end_time": None,
                    "status": ev.get("new_status"),
                }
                active_map[bid] = rec
                records.append(rec)
            else:
                active_map[bid]["status"] = ev.get("new_status")
        elif action == "RELEASE" or (action == "STATUS_UPDATE" and ev.get("new_status") == "AVAILABLE"):
            if bid in active_map:
                active_map[bid]["end_time"] = ev.get("created_at")
                active_map[bid]["status"] = "RELEASED"
                del active_map[bid]

    # Sync any currently active block status
    block_status_map = {b["block_id"]: b["status"] for b in blocks}
    for bid, rec in active_map.items():
        if bid in block_status_map:
            rec["status"] = block_status_map[bid]

    return list(reversed(records))


def render_reservations_page(
    blocks: list[dict[str, Any]],
    trucks: dict[str, dict[str, Any]],
    events: list[dict[str, Any]],
) -> None:
    """Section 9: Dedicated Reservation Management Page."""
    active_res = [b for b in blocks if b["status"] in ("RESERVED", "OCCUPIED")]
    avail_blocks = [b for b in blocks if b["status"] == "AVAILABLE"]

    k1, k2, k3 = st.columns(3)
    with k1:
        render_kpi_card("Active Reservations", str(len(active_res)), "🔒", "RESERVED or OCCUPIED")
    with k2:
        render_kpi_card("Available for Booking", str(len(avail_blocks)), "✅", "Ready 50m segments")
    with k3:
        render_kpi_card("Total Logged Events", str(len(events)), "📜", "SQLite audit trail")

    col_new, col_active = st.columns([1, 1])

    with col_new:
        st.markdown("#### New Reservation")
        if not blocks:
            render_empty_state("No Blocks Defined", "Define a road block in Block Management first.", "🛣️")
        else:
            sel_blk = st.selectbox("Select Road Block", options=[b["block_id"] for b in blocks], key="res_new_blk")
            blk_obj = next(b for b in blocks if b["block_id"] == sel_blk)
            if blk_obj["status"] != "AVAILABLE":
                st.warning(
                    f"Conflict Warning: `{sel_blk}` is currently **{blk_obj['status']}** "
                    f"(held by `{blk_obj.get('occupied_by') or blk_obj.get('reserved_by') or 'system'}`). "
                    "Reserving it will be rejected by the conflict-prevention engine."
                )

            known_trucks = list(trucks.keys())
            res_truck = st.text_input(
                "Truck ID *",
                value=known_trucks[0] if known_trucks else "",
                placeholder="Enter Truck node_id",
                key="res_new_truck",
            )
            if st.button("Confirm Reservation", use_container_width=True):
                if not res_truck.strip():
                    st.error("Truck ID is required.")
                else:
                    ok, resp = api_request("POST", f"/blocks/{sel_blk}/reserve", {"truck_id": res_truck.strip()})
                    if ok:
                        st.success(f"Block {sel_blk} reserved for Truck {res_truck.strip()}.")
                        st.rerun()
                    else:
                        st.error(resp.get("error", "Reservation rejected."))

    with col_active:
        st.markdown("#### Active Reservations")
        if not active_res:
            render_empty_state("No Active Reservations", "All defined blocks are currently unreserved.", "🔓")
        else:
            for blk in active_res:
                holder = blk.get("occupied_by") or blk.get("reserved_by") or "Unknown"
                c_info, c_btn = st.columns([3, 1])
                with c_info:
                    st.markdown(
                        f"**{blk['block_id']}** ({blk['name']}) — {status_badge(blk['status'])}<br>"
                        f"<span style='font-size:0.82rem;color:#94a3b8;'>Truck: <code>{holder}</code> · "
                        f"Start: {blk.get('reserved_at') or '—'}</span>",
                        unsafe_allow_html=True,
                    )
                with c_btn:
                    if st.button("Cancel / Release", key=f"rel_{blk['block_id']}", use_container_width=True):
                        ok, resp = api_request("POST", f"/blocks/{blk['block_id']}/release", {"force": True})
                        if ok:
                            st.success(f"Released {blk['block_id']}.")
                            st.rerun()
                        else:
                            st.error(resp.get("error", "Release failed."))

    st.markdown("#### Reservation History")
    records = _build_reservation_records(events, blocks)
    if records:
        st.dataframe(pd.DataFrame(records), use_container_width=True, hide_index=True)
    else:
        render_empty_state("No Reservation History", "Reservation and release records will appear here.", "📋")

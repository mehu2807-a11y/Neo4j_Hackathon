"""Shared helpers and tab views for the FleetKit Streamlit app."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from app.run_io import (
    cached_city_centre_depot,
    cached_propose_depots,
    ensure_demo_run,
)


def render_empty_state(
    tab_title: str,
    guidance: str,
    key_prefix: str,
) -> None:
    """Render a consistent, actionable empty state when no run is loaded yet."""
    st.info(f"**{tab_title}** — {guidance}")
    demo_id = ensure_demo_run()
    if demo_id:
        if st.button("Load bundled Madison demo run (< 2s)", key=f"{key_prefix}_load_demo"):
            st.session_state["active_run_id"] = demo_id
            st.rerun()


def render_depots_and_costs_setup(
    active_feed_path: Path | None,
    active_date: str | None,
) -> None:
    """Render Input 3 (Depots table) and Input 5 (Cost assumptions) cleanly in session state."""
    st.subheader("Depots (vehicles pull out and pull in here)")
    if active_feed_path and active_feed_path.exists():
        mtime = active_feed_path.stat().st_mtime
        if st.session_state.get("_depot_init_feed") != str(active_feed_path):
            try:
                st.session_state["depots_rows"] = cached_city_centre_depot(str(active_feed_path), mtime)
                st.session_state["_depot_init_feed"] = str(active_feed_path)
                st.session_state["depot_guess_mode"] = "city_centre"
            except Exception as exc:
                st.error(f"Could not read stop coordinates for default depot: {exc}")

    col_btn1, col_btn2 = st.columns([1, 1])
    with col_btn1:
        if st.button("Propose depots from earliest/latest trips", key="btn_propose_depots"):
            if active_feed_path and active_feed_path.exists() and active_date:
                try:
                    mtime = active_feed_path.stat().st_mtime
                    st.session_state["depots_rows"] = cached_propose_depots(
                        str(active_feed_path), active_date, mtime
                    )
                    st.session_state["depot_guess_mode"] = "proposed_guess"
                except Exception as exc:
                    st.error(f"Could not propose depots: {exc}")
            else:
                st.warning("Select a valid GTFS feed and date in the sidebar first.")
    with col_btn2:
        if st.button("Reset to city-centre depot (default)", key="btn_reset_depot_center"):
            if active_feed_path and active_feed_path.exists():
                try:
                    mtime = active_feed_path.stat().st_mtime
                    st.session_state["depots_rows"] = cached_city_centre_depot(str(active_feed_path), mtime)
                    st.session_state["depot_guess_mode"] = "city_centre"
                except Exception as exc:
                    st.error(f"Could not reset depot: {exc}")

    mode = st.session_state.get("depot_guess_mode", "city_centre")
    rows = st.session_state.get("depots_rows") or [
        {"id": "D_CENTER", "name": "City Centre Depot (assumed)", "lat": 43.0731, "lon": -89.4012}
    ]
    if mode == "proposed_guess":
        st.info(
            "Proposed depot locations are a **guess** from the first/last stops of the earliest and "
            "latest trips on the chosen date. Edit latitude/longitude directly if you know real garages."
        )
    elif len(rows) <= 1:
        st.warning(
            "Single city-centre depot active (default): the depot assignment rule (R2/R8) is loose, "
            "and closing a depot cannot run with fewer than 2 depots."
        )

    edited = st.data_editor(
        rows,
        num_rows="dynamic",
        key="depots_editor",
        column_config={
            "id": st.column_config.TextColumn("Depot ID"),
            "name": st.column_config.TextColumn("Depot name"),
            "lat": st.column_config.NumberColumn("Latitude (deg)", format="%.6f"),
            "lon": st.column_config.NumberColumn("Longitude (deg)", format="%.6f"),
        },
        width="stretch",
    )
    st.session_state["depots_rows"] = edited

    st.divider()
    st.subheader("Cost inputs (stated assumption)")
    if "cost_use_custom" not in st.session_state:
        st.session_state["cost_use_custom"] = False
    use_custom = st.checkbox(
        "Use my own numbers (override config.yaml assumptions)",
        key="cost_use_custom",
    )
    if not use_custom:
        st.session_state["cost_vehicle_year_usd"] = 300000
        st.session_state["cost_driver_hour_usd"] = 35.0
        st.session_state["cost_fuel_km_usd"] = 0.45

    c1, c2, c3 = st.columns(3)
    with c1:
        st.number_input(
            "Vehicle per year (USD/yr — assumption)",
            min_value=10000,
            max_value=2000000,
            step=10000,
            key="cost_vehicle_year_usd",
            disabled=not use_custom,
        )
    with c2:
        st.number_input(
            "Driver per hour (USD/hr — assumption)",
            min_value=5.0,
            max_value=250.0,
            step=1.0,
            key="cost_driver_hour_usd",
            disabled=not use_custom,
        )
    with c3:
        st.number_input(
            "Fuel per km (USD/km — assumption)",
            min_value=0.05,
            max_value=10.0,
            step=0.05,
            key="cost_fuel_km_usd",
            disabled=not use_custom,
        )

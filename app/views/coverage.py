"""Coverage & new route suggestion tab (Part 3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pydeck as pdk
import streamlit as st

from app.run_io import (
    run_add_routes_guarded,
    save_uploaded_demand,
    update_coverage_for_run,
)
from app.views import render_empty_state

_CORRIDOR_PALETTE = [
    [37, 99, 235, 240],
    [16, 185, 129, 240],
    [168, 85, 247, 240],
    [236, 72, 153, 240],
    [234, 179, 8, 240],
]


def _render_honesty_block(demand_source: str, added_flag: bool) -> None:
    if demand_source == "proxy":
        st.error(
            "**Demand is a proxy** — No demand CSV or GHSL population raster was supplied, "
            "so stop density stands in for unserved demand. Treat these corridors as spatial gap screening only."
        )
    st.warning(
        "**Screening tool notice (what these numbers mean):**\n"
        "- **Demand proxy vs measured demand:** "
        + (
            "Stop-density proxy is active (population/jobs CSV not uploaded). "
            if demand_source == "proxy"
            else f"Using supplied `{demand_source}` demand weights; stop-level boarding validation still required. "
        )
        + "\n- **Headway is a choice, not a result:** Changing headway changes vehicle requirements mechanically.\n"
        "- **Network design disclaimer:** FleetKit screens straight-line and feeder corridors using exact CP-SAT subset selection "
        "within the heuristic candidate corridor pool (optimal only within generated candidate corridors, not over all possible streets). A transit planner must still lay out "
        "curbside stops, lay-bys, signals, and turnarounds.\n"
        "- **Base fleet independence:** The main fleet number on the Result tab does **not** include these new routes "
        + ("(candidate scenario tested separately below)." if added_flag else "until you click **Add to plan**.")
    )


def render_coverage_tab(bundle: dict[str, Any] | None) -> None:
    """Render Tab 6 (Coverage and new routes) with demand inputs, map, table, and guarded add-to-plan."""
    if not bundle:
        render_empty_state(
            "Coverage and new routes",
            "Run a timetable plan first (or load the demo run) to screen missing bus corridors and walk-radius coverage.",
            "coverage",
        )
        return

    with st.expander("Coverage & corridor screening inputs (units & defaults)", expanded=False):
        up_demand = st.file_uploader(
            "Demand CSV (optional: latitude, longitude, weight — weight is people, jobs or trips)",
            type=["csv"],
            key=f"cov_demand_upload_{bundle['run_id']}",
        )
        st.download_button(
            "Download blank demand CSV template (latitude, longitude, weight)",
            data="latitude,longitude,weight\n43.0731,-89.4012,500\n",
            file_name="demand_template.csv",
            mime="text/csv",
            key=f"btn_dl_demand_tpl_{bundle['run_id']}",
        )
        for k_def, v_def in (
            ("cov_walk_radius_m", 400),
            ("cov_stop_spacing_m", 400),
            ("cov_budget_vehicles", 5),
            ("cov_max_routes", 3),
            ("cov_headway_min", 15),
            ("cov_speed_kmh", 20),
        ):
            if k_def not in st.session_state:
                st.session_state[k_def] = v_def
        c1, c2, c3 = st.columns(3)
        with c1:
            walk_r = st.slider(
                "Walk radius (meters)",
                min_value=200,
                max_value=1200,
                step=50,
                key="cov_walk_radius_m",
            )
            spacing = st.slider(
                "Stop spacing (meters)",
                min_value=300,
                max_value=800,
                step=50,
                key="cov_stop_spacing_m",
            )
        with c2:
            budget = st.number_input(
                "Budget: maximum extra vehicles (vehicles)",
                min_value=1,
                max_value=30,
                step=1,
                key="cov_budget_vehicles",
            )
            max_k = st.number_input(
                "Maximum routes to suggest k (routes)",
                min_value=1,
                max_value=10,
                step=1,
                key="cov_max_routes",
            )
        with c3:
            hw = st.number_input(
                "Headway for new route (minutes)",
                min_value=5,
                max_value=60,
                step=5,
                key="cov_headway_min",
            )
            spd = st.number_input(
                "Corridor operating speed (km/h)",
                min_value=10,
                max_value=45,
                step=2,
                key="cov_speed_kmh",
            )

        if st.button("Run coverage screening", key=f"btn_run_cov_{bundle['run_id']}"):
            try:
                d_spec = None
                if up_demand is not None:
                    p_csv = save_uploaded_demand(up_demand.getvalue(), up_demand.name)
                    d_spec = str(p_csv)
                cov_params = {
                    "demand_spec": d_spec,
                    "walk_radius_m": walk_r,
                    "stop_spacing_m": spacing,
                    "budget_vehicles": budget,
                    "max_routes": max_k,
                    "headway_min": hw,
                    "speed_kmh": spd,
                }
                with st.spinner("Clustering uncovered cells and running submodular greedy selection..."):
                    cov_res = update_coverage_for_run(bundle, cov_params)
                st.session_state[f"cov_live_{bundle['run_id']}"] = cov_res
                st.success("Coverage analysis updated.")
            except Exception as exc:
                st.error(f"Coverage screening failed: {exc}")

    cov_res = st.session_state.get(f"cov_live_{bundle['run_id']}") or bundle.get("coverage") or {}
    cov_m = bundle["metrics"].get("coverage") or cov_res.get("coverage") or {}
    rts_m = bundle["metrics"].get("routes") or cov_res.get("routes") or {}
    if f"cov_live_{bundle['run_id']}" in st.session_state:
        cov_m = cov_res.get("coverage") or cov_m
        rts_m = cov_res.get("routes") or rts_m

    demand_source = str(cov_m.get("demand_source", "proxy"))
    with_routes_state = st.session_state.get(f"with_routes_res_{bundle['run_id']}") or bundle.get("with_routes")
    _render_honesty_block(demand_source, added_flag=bool(with_routes_state))

    before_pct = float(cov_m.get("covered_share", 0.0)) * 100.0
    after_pct = float(rts_m.get("coverage_share_after", 0.0)) * 100.0
    walk_used = int(cov_m.get("walk_radius_m", 400))

    share_label = "Population covered" if demand_source == "population" else "Stop-access share (proxy, not people)"
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric(f"{share_label} before (%)", f"{before_pct:.1f}%")
    c2.metric(f"{share_label} after (%)", f"{after_pct:.1f}%", delta=f"{after_pct - before_pct:+.1f}%")
    c3.metric("Corridors chosen (count)", f"{int(rts_m.get('chosen', 0))} / {int(rts_m.get('candidates', 0))}")
    c4.metric("Vehicles added (vehicles)", f"{int(rts_m.get('vehicles_added', 0))}")
    c5.metric("Gain per vehicle (units/veh)", f"{float(rts_m.get('gain_per_vehicle', 0.0)):.1f}")

    if demand_source == "population":
        st.caption(
            f"Demand: residents, {cov_m.get('source_url') or 'population file'} "
            f"({cov_m.get('demand_clip') or ''}). Side by side, the stop-density proxy gives a stop-access share of "
            f"{float(cov_m.get('stop_access_share') or 0.0) * 100:.1f}% (geometry near stops, not people)."
        )
    sel_m = rts_m.get("selection") or {}
    st.markdown(
        f"**{before_pct:.1f}%** of {demand_source} demand lies within **{walk_used} m** of a served stop today; "
        f"**{after_pct:.1f}%** after adding the top **{int(rts_m.get('chosen', 0))}** corridor(s) "
        f"(selection: `{sel_m.get('method', 'exact_cpsat')}`, status=`{sel_m.get('solver_status', '-')}`, "
        f"optimal within candidate set=`{sel_m.get('optimal_within_candidate_set', False)}`)."
    )

    corridors = cov_res.get("corridors") or []
    selected_idx = None
    if corridors:
        labels = ["All corridors (no stop circles)"] + [
            f"#{c['rank']} — {c['endpoints']} ({c['length_km']} km, {c['vehicles']} veh)"
            for c in corridors
        ]
        sel_label = st.selectbox(
            "Select corridor to show walk-radius stop circles",
            labels,
            key=f"cov_circle_sel_{bundle['run_id']}",
        )
        if sel_label != labels[0]:
            selected_idx = labels.index(sel_label) - 1

    # Map rendering via PyDeck (no API key)
    st.caption("Map key: **Grey lines** = Existing routes | **Grey dots** = Served stops | **Orange** = Uncovered demand | **Colored numbered lines** = Suggested corridors | **Blue circles** = Walk radius")
    center = cov_res.get("center") or [43.0731, -89.4012]
    layers = []

    ex_routes = cov_res.get("existing_routes") or []
    if ex_routes:
        route_paths = [{"path": [[pt[1], pt[0]] for pt in rt["coords"]], "route_id": rt["route_id"]} for rt in ex_routes]
        layers.append(
            pdk.Layer(
                "PathLayer",
                data=route_paths,
                get_path="path",
                get_color=[150, 158, 170, 120],
                width_scale=4,
                width_min_pixels=1,
            )
        )

    uncov_cells = cov_res.get("uncovered_cells") or []
    if uncov_cells:
        layers.append(
            pdk.Layer(
                "ScatterplotLayer",
                data=uncov_cells,
                get_position="[lon, lat]",
                get_fill_color=[249, 115, 22, 95],
                get_radius=120,
                pickable=False,
            )
        )

    served_stops = cov_res.get("served_stops") or []
    if served_stops:
        layers.append(
            pdk.Layer(
                "ScatterplotLayer",
                data=served_stops,
                get_position="[lon, lat]",
                get_fill_color=[100, 116, 139, 160],
                get_radius=45,
                pickable=False,
            )
        )

    if corridors:
        corr_paths = []
        corr_labels = []
        for idx, c in enumerate(corridors):
            col = _CORRIDOR_PALETTE[idx % len(_CORRIDOR_PALETTE)]
            coords = c.get("coords") or []
            if len(coords) >= 2:
                corr_paths.append(
                    {
                        "path": [[pt[1], pt[0]] for pt in coords],
                        "color": col,
                        "name": f"#{c['rank']} {c['endpoints']}",
                        "vehicles": c["vehicles"],
                        "gain": c["gain"],
                    }
                )
                mid = coords[len(coords) // 2]
                corr_labels.append({"lat": mid[0], "lon": mid[1], "text": f"#{c['rank']}"})
        if corr_paths:
            layers.append(
                pdk.Layer(
                    "PathLayer",
                    data=corr_paths,
                    get_path="path",
                    get_color="color",
                    width_scale=14,
                    width_min_pixels=4,
                    pickable=True,
                )
            )
            layers.append(
                pdk.Layer(
                    "TextLayer",
                    data=corr_labels,
                    get_position="[lon, lat]",
                    get_text="text",
                    get_size=18,
                    get_color=[15, 23, 42, 255],
                )
            )

        if selected_idx is not None:
            sel_c = corridors[selected_idx]
            walk_stops = sel_c.get("stops") or []
            if walk_stops:
                layers.append(
                    pdk.Layer(
                        "ScatterplotLayer",
                        data=walk_stops,
                        get_position="[lon, lat]",
                        get_fill_color=[37, 99, 235, 55],
                        get_line_color=[37, 99, 235, 220],
                        stroked=True,
                        line_width_min_pixels=2,
                        get_radius=walk_used,
                    )
                )

    st.pydeck_chart(
        pdk.Deck(
            map_style=None,
            initial_view_state=pdk.ViewState(latitude=float(center[0]), longitude=float(center[1]), zoom=11.0),
            layers=layers,
            tooltip={"text": "{name} | Vehicles: {vehicles} | Gain: {gain}"},
        ),
        width="stretch",
    )

    if corridors:
        df_c = pd.DataFrame(
            [
                {
                    "Rank": f"#{c['rank']}",
                    "Type": c.get("kind", "corridor"),
                    "Endpoints": c["endpoints"],
                    "Length (km)": float(c["length_km"]),
                    "New stops (count)": int(c["new_stops"]),
                    "Stops outside existing walk radius (count)": int(c["truly_new_stops"]),
                    "Demand covered (units)": float(c["demand_covered"]),
                    "Marginal gain (units)": float(c["gain"]),
                    "Vehicles needed (vehicles)": int(c["vehicles"]),
                    "Cost per year (USD/yr — assumption)": int(c["cost_year_usd"]),
                    "Cost per 1,000 reached (USD/1k)": (
                        int(c["cost_per_1k_reached"]) if c.get("cost_per_1k_reached") is not None else None
                    ),
                }
                for c in corridors
            ]
        )
        st.subheader("Suggested corridors")
        st.dataframe(df_c, width="stretch", hide_index=True)

        st.subheader("Test adding suggested corridors into the vehicle scheduling model")
        if st.button("Add to plan (guarded scenario test)", key=f"btn_add_routes_{bundle['run_id']}"):
            try:
                with st.spinner("Converting corridors to headway trips and running vehicle scheduler (base plan preserved)..."):
                    add_res = run_add_routes_guarded(bundle, cov_res)
                st.session_state[f"with_routes_res_{bundle['run_id']}"] = add_res
                with_routes_state = add_res
            except Exception as exc:
                st.error(f"Add-to-plan failed without modifying base plan: {exc}")

        if with_routes_state:
            if with_routes_state.get("ok"):
                a1, a2, a3 = st.columns(3)
                a1.metric("Old fleet (base vehicles)", f"{with_routes_state.get('old_vehicles')}")
                a2.metric(
                    "New fleet with routes (vehicles)",
                    f"{with_routes_state.get('new_vehicles')}",
                    delta=f"+{with_routes_state.get('vehicles_delta')} vehicles",
                    delta_color="inverse",
                )
                a3.metric("Added trips (count)", f"{with_routes_state.get('added_trips')}")
                st.success(
                    "Combined schedule solved legally and saved as `scenario_with_routes.json` / "
                    "`plan_with_routes.json` (base plan preserved untouched)."
                )
            else:
                st.error(
                    f"Guarded add-to-plan did not pass: {with_routes_state.get('error')}. "
                    "Kept separately as a scenario; base plan was NOT overwritten."
                )
    else:
        st.info("No qualifying corridors found within the current length/overlap/budget limits.")

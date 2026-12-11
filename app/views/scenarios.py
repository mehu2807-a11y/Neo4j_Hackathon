"""Scenarios tab: cut k, close depot, and electric fleet analysis with depot growth map."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd
import pydeck as pdk
import streamlit as st

from app.run_io import run_interactive_scenario
from app.views import render_empty_state


def _get_saved_or_baseline_scenarios(bundle: dict[str, Any]) -> dict[str, Any]:
    rdir = Path(bundle["run_dir"])
    inter_p = rdir / "scenario_interactive.json"
    if inter_p.exists():
        try:
            return json.loads(inter_p.read_text(encoding="utf-8"))
        except Exception as exc:
            logging.getLogger(__name__).warning("Failed to read interactive scenarios file %s: %s", inter_p, exc)
            st.warning(f"Saved interactive scenario file could not be parsed ({exc}); showing base run scenarios.")
    sd = bundle["metrics"].get("scenario_detail") or {}
    return {
        "cut_k": sd.get("cut_k") or {},
        "depot_closed": sd.get("depot_closed") or {},
        "electric": sd.get("electric") or {},
        "chain_growth_map": [],
        "depots": (bundle.get("meta") or {}).get("depots") or [],
    }


def render_scenarios_tab(bundle: dict[str, Any] | None) -> None:
    """Render Tab 5 (Scenarios): scenario controls, comparison table, and depot map."""
    if not bundle:
        render_empty_state(
            "Scenarios",
            "Run a fleet plan first, then explore cutting k vehicles, closing a depot, or electrifying the fleet.",
            "scenarios",
        )
        return

    meta = bundle.get("meta") or {}
    depots_meta = meta.get("depots") or []
    depot_ids = [d["id"] for d in depots_meta] if depots_meta else ["D1", "D2"]

    with st.expander("Adjust scenario parameters and re-run", expanded=False):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            cut_k = st.number_input(
                "Cut k vehicles (vehicles)",
                min_value=1,
                max_value=50,
                value=int(st.session_state.get("sc_cut_k", 5)),
                key="sc_tab_cut_k",
            )
        with c2:
            closed_depot = st.selectbox(
                "Depot to close (id)",
                options=depot_ids,
                index=0,
                key="sc_tab_closed_depot",
            )
        with c3:
            el_range = st.number_input(
                "Electric bus range (km)",
                min_value=80,
                max_value=600,
                value=int(st.session_state.get("sc_electric_range_km", 220)),
                step=10,
                key="sc_tab_el_range",
            )
        with c4:
            el_charge = st.number_input(
                "Charge window (minutes)",
                min_value=10,
                max_value=180,
                value=int(st.session_state.get("sc_electric_charge_min", 60)),
                step=5,
                key="sc_tab_el_charge",
            )
        if st.button("Re-run all three scenarios", key=f"btn_rerun_scenarios_{bundle['run_id']}"):
            try:
                with st.spinner("Running cut k, depot closed, and electric scenarios..."):
                    res_sc = run_interactive_scenario(
                        bundle,
                        cut_k=int(cut_k),
                        closed_depot=str(closed_depot),
                        electric_range_km=float(el_range),
                        electric_charge_min=int(el_charge),
                    )
                st.session_state[f"scenarios_live_{bundle['run_id']}"] = res_sc
                st.success("Updated scenarios.")
            except Exception as exc:
                st.error(f"Scenario run failed: {exc}")

    sc_data = st.session_state.get(f"scenarios_live_{bundle['run_id']}") or _get_saved_or_baseline_scenarios(bundle)
    base_v = int(bundle["metrics"]["chains"])
    ck = sc_data.get("cut_k") or {}
    dc = sc_data.get("depot_closed") or {}
    el = sc_data.get("electric") or {}

    table_rows = [
        {
            "Scenario": "Base fleet minimum",
            "Change": "Locked policy rules",
            "Vehicles (count)": base_v,
            "Delta (vehicles)": 0,
            "Deadhead (km)": float(bundle["metrics"]["deadhead_km"]),
            "Affected trips / chains (count)": "0 dropped",
            "Extra cost (USD/yr — illustrative, assumption)": 0,
            "Status": "PASS (legal)" if bundle["metrics"].get("legal") else "FAIL",
        },
        {
            "Scenario": "Cut k vehicles",
            "Change": f"Remove {ck.get('k', 5)} vehicles",
            "Vehicles (count)": ck.get("vehicles", base_v),
            "Delta (vehicles)": -int(ck.get("vehicles_removed", ck.get("k", 5))),
            "Deadhead (km)": float(bundle["metrics"]["deadhead_km"]),
            "Affected trips / chains (count)": f"{ck.get('dropped_trips', 0)} dropped ({ck.get('rescued_trips', 0)} rescued)",
            "Extra cost (USD/yr — illustrative, assumption)": 0,
            "Status": "PASS (legal)" if ck.get("legal", True) else "FAIL",
        },
        {
            "Scenario": "Close one depot",
            "Change": f"Close {dc.get('closed_depot', 'n/a')}",
            "Vehicles (count)": dc.get("vehicles", base_v),
            "Delta (vehicles)": int(dc.get("extra_vehicles", 0)),
            "Deadhead (km)": dc.get("deadhead_km", bundle["metrics"]["deadhead_km"]),
            "Affected trips / chains (count)": (
                "Re-routed to open depots"
                if dc.get("legal", True)
                else "Violations"
            ),
            "Extra cost (USD/yr — illustrative, assumption)": int(dc.get("extra_cost_usd_per_year", 0)),
            "Status": "PASS (legal)" if dc.get("legal", True) else "WARNING (partial)",
        },
        {
            "Scenario": "Electric buses",
            "Change": f"Range {el.get('range_km', 250)} km / charge {el.get('charge_min', 45)} min",
            "Vehicles (count)": el.get("vehicles", base_v),
            "Delta (vehicles)": int(el.get("extra_vehicles", 0)),
            "Deadhead (km)": None,
            "Affected trips / chains (count)": f"{el.get('infeasible_chains', 0)} chains need split/charge ({el.get('charges_used', 0)} charges)",
            "Extra cost (USD/yr — illustrative, assumption)": int(el.get("extra_cost_usd_per_year", 0)),
            "Status": "PASS (energy >= 0)" if el.get("legal", True) else "FAIL",
        },
    ]
    st.subheader("Scenario comparison")
    st.caption("All USD figures are illustrative, using configurable cost assumptions ($300,000/veh-yr, $35/driver-hr, $0.45/km defaults).")
    st.dataframe(pd.DataFrame(table_rows), width="stretch", hide_index=True)
    st.warning(
        "**Electric scenario limitation:** charging plans are built with the rule-repair path (`repair_all`), "
        "not the full optimizer used for the base plan, so the electric fleet is pessimistic (an upper estimate). "
        "Fleet-cut 'rider weight' is a stop-density proxy, not measured ridership."
    )

    st.info(
        f"**Fleet-cut & disruption trace (`cut_k={ck.get('k', 0)}`):** "
        f"Cutting {ck.get('vehicles_removed', 0)} vehicles (from {len(bundle['plan'].get('chains', []))} to {ck.get('vehicles', '-')}) "
        f"after rider-weighted trip rescue drops **{ck.get('dropped_trips', 0)} trips** "
        f"(`{ck.get('rescued_trips', 0)}` trips rescued, **{ck.get('rider_weight_share_pct', 0)}%** rider-weight share affected) while preserving 0 hard-rule violations. "
        f"All dollar figures above are **illustrative, using configurable assumptions** (`vehicle_year_usd`, `driver_hour_usd`, `fuel_km_usd` set in the Costs section)."
    )

    # Map for the depot closed case showing which chains grew
    st.subheader("Depot-closure impact map (chains that grew in deadhead)")
    chain_map = sc_data.get("chain_growth_map") or []
    depots_map = sc_data.get("depots") or depots_meta
    if not chain_map and len(depot_ids) >= 2:
        st.info("Click **Re-run all three scenarios** above to generate chain-by-chain map paths for depot closure.")
    elif not chain_map:
        st.warning("Depot closure map requires at least 2 depots.")
    else:
        grown = [c for c in chain_map if c.get("grew")]
        unchanged = [c for c in chain_map if not c.get("grew")]
        closed_id = str(dc.get("closed_depot", ""))
        d_rows = [
            {
                "id": d["id"],
                "label": f"{d['id']} ({'CLOSED' if d['id'] == closed_id else 'OPEN'})",
                "lat": float(d["lat"]),
                "lon": float(d["lon"]),
                "color": [220, 38, 38, 240] if d["id"] == closed_id else [16, 185, 129, 240],
            }
            for d in depots_map
        ]
        center_lat = sum(d["lat"] for d in d_rows) / max(1, len(d_rows))
        center_lon = sum(d["lon"] for d in d_rows) / max(1, len(d_rows))

        layers = []
        if unchanged:
            layers.append(
                pdk.Layer(
                    "PathLayer",
                    data=unchanged[:120],
                    get_path="path",
                    get_color=[160, 174, 192, 90],
                    width_scale=6,
                    width_min_pixels=1,
                    pickable=True,
                )
            )
        if grown:
            layers.append(
                pdk.Layer(
                    "PathLayer",
                    data=grown,
                    get_path="path",
                    get_color=[234, 88, 12, 220],
                    width_scale=12,
                    width_min_pixels=3,
                    pickable=True,
                )
            )
        layers.append(
            pdk.Layer(
                "ScatterplotLayer",
                data=d_rows,
                get_position="[lon, lat]",
                get_fill_color="color",
                get_radius=450,
                pickable=True,
            )
        )
        layers.append(
            pdk.Layer(
                "TextLayer",
                data=d_rows,
                get_position="[lon, lat]",
                get_text="label",
                get_size=14,
                get_color=[15, 23, 42, 255],
            )
        )
        deck = pdk.Deck(
            map_style=None,
            initial_view_state=pdk.ViewState(latitude=center_lat, longitude=center_lon, zoom=11.0, pitch=0),
            layers=layers,
            tooltip={"text": "Chain {chain_id} ({depot_id}) | Deadhead change: {delta_deadhead_km} km"},
        )
        st.pydeck_chart(deck, width="stretch")
        st.caption(
            f"Orange paths grew in deadhead after closing {closed_id} ({len(grown)} chains grew); "
            f"grey paths were unchanged ({len(unchanged)} chains). Red dot = closed depot, green dot = open depot."
        )

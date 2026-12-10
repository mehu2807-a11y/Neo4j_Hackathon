"""Plan tab: Plotly Gantt chart of every vehicle chain with vehicle selection."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from app.views import render_empty_state

_REF_DAY = dt.datetime(2026, 12, 10, 0, 0, 0)

_ACTION_COLORS = {
    "trip": "#2563EB",
    "deadhead": "#94A3B8",
    "pullout": "#64748B",
    "pullin": "#475569",
    "break": "#F59E0B",
    "charge": "#10B981",
}


@st.cache_data(show_spinner=False)
def _build_gantt_figure(
    run_id: str,
    sel_depot: str,
    sort_mode: str,
    view_slice: str,
    chains: list[dict[str, Any]],
) -> tuple[Any, list[dict[str, Any]]]:
    """Build and cache Plotly Gantt timeline keyed by run_id, depot filter, sort order, and slice."""
    _ = run_id
    filtered = chains if sel_depot == "All depots" else [c for c in chains if c.get("depot_id") == sel_depot]
    if sort_mode == "Highest deadhead (km)":
        filtered = sorted(filtered, key=lambda c: (-float(c.get("deadhead_km", 0.0)), int(c["id"])))
    elif sort_mode == "Longest driving (h)":
        filtered = sorted(filtered, key=lambda c: (-int(c.get("drive_s", 0)), int(c["id"])))
    elif sort_mode == "Shortest driving (h)":
        filtered = sorted(filtered, key=lambda c: (int(c.get("drive_s", 0)), int(c["id"])))
    else:
        filtered = sorted(filtered, key=lambda c: int(c["id"]))

    if view_slice == "First 40 chains":
        filtered = filtered[:40]
    elif view_slice == "Top 40 deadhead":
        filtered = sorted(filtered, key=lambda c: (-float(c.get("deadhead_km", 0.0)), int(c["id"])))[:40]
    elif view_slice == "Bottom 40 shortest shifts":
        filtered = sorted(filtered, key=lambda c: (int(c.get("drive_s", 0)), int(c["id"])))[:40]

    rows: list[dict[str, Any]] = []
    for ch in filtered:
        cid = int(ch["id"])
        label = f"Veh {cid:03d} ({ch.get('depot_id') or '-'})"
        for it in ch["items"]:
            st_s = int(it["start_s"])
            en_s = max(st_s + 30, int(it["end_s"]))  # visible bar width for brief deadheads
            kind = str(it.get("type", "trip"))
            rows.append(
                {
                    "Vehicle": label,
                    "chain_id": cid,
                    "Action": kind,
                    "Start": _REF_DAY + dt.timedelta(seconds=st_s),
                    "Finish": _REF_DAY + dt.timedelta(seconds=en_s),
                    "Trip": str(it.get("trip_id") or kind),
                    "From stop": str(it.get("from_stop") or ""),
                    "To stop": str(it.get("to_stop") or ""),
                    "Distance (km)": round(float(it.get("km", 0.0)), 2),
                }
            )

    df = pd.DataFrame(rows)
    height_px = max(460, min(2200, len(filtered) * 16 + 120))
    fig = px.timeline(
        df,
        x_start="Start",
        x_end="Finish",
        y="Vehicle",
        color="Action",
        color_discrete_map=_ACTION_COLORS,
        hover_data=["Trip", "From stop", "To stop", "Distance (km)", "chain_id"],
        custom_data=["chain_id"],
        title=f"Vehicle Chains Timeline ({len(filtered)} vehicles shown — time of day)",
    )
    fig.update_yaxes(autorange="reversed", title="Vehicle chain")
    fig.update_xaxes(tickformat="%H:%M", title="Time of day (HH:MM)")
    fig.update_layout(height=height_px, margin=dict(l=10, r=10, t=45, b=10))
    return fig, filtered


def render_plan_tab(bundle: dict[str, Any] | None) -> None:
    """Render Tab 2 (Plan) — Plotly Gantt chart of every chain."""
    if not bundle:
        render_empty_state(
            "Plan",
            "Run a timetable plan first to see the full Gantt timeline of every vehicle chain.",
            "plan",
        )
        return

    plan = bundle["plan"]
    chains = plan.get("chains") or []
    if not chains:
        st.warning("This plan contains 0 vehicle chains.")
        return

    chain_ids = [int(c["id"]) for c in chains]
    cur_sel = st.session_state.get("selected_chain_id", chain_ids[0])
    if cur_sel not in chain_ids:
        cur_sel = chain_ids[0]
        st.session_state["selected_chain_id"] = cur_sel

    depot_opts = ["All depots"] + sorted({str(c.get("depot_id") or "") for c in chains if c.get("depot_id")})
    c_filt, c_sort, c_slice, c_veh = st.columns([1, 1, 1, 1.4])
    with c_filt:
        sel_depot = st.selectbox("Filter by depot (optional)", depot_opts, key="plan_depot_filter")
    with c_sort:
        sort_mode = st.selectbox(
            "Order vehicles by",
            ["Vehicle ID", "Highest deadhead (km)", "Longest driving (h)", "Shortest driving (h)"],
            key="plan_sort_order",
        )
    with c_slice:
        view_slice = st.selectbox(
            "Show chains",
            ["All vehicles", "First 40 chains", "Top 40 deadhead", "Bottom 40 shortest shifts"],
            key="plan_view_slice",
        )

    fig, shown_chains = _build_gantt_figure(str(bundle["run_id"]), sel_depot, sort_mode, view_slice, chains)
    shown_ids = [int(c["id"]) for c in shown_chains] or chain_ids

    with c_veh:
        chosen = st.selectbox(
            "Selected vehicle (Duty sheet tab)",
            shown_ids,
            index=(shown_ids.index(cur_sel) if cur_sel in shown_ids else 0),
            format_func=lambda cid: f"Vehicle #{cid}",
            key="plan_vehicle_select",
        )
        st.session_state["selected_chain_id"] = int(chosen)

    sel_obj = next((c for c in chains if int(c["id"]) == int(chosen)), chains[0])
    drives_h = sorted(float(c.get("drive_s", 0)) / 3600.0 for c in shown_chains)
    med_h = drives_h[len(drives_h) // 2] if drives_h else 0.0
    tot_dh_shown = sum(float(c.get("deadhead_km", 0.0)) for c in shown_chains)
    tot_brks = sum(sum(1 for it in c.get("items", []) if it.get("type") == "break") for c in shown_chains)

    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Vehicles in view (count)", f"{len(shown_chains)} / {len(chains)}")
    s2.metric("Median shift driving (hours)", f"{med_h:.2f} h")
    s3.metric("Deadhead in view (km)", f"{tot_dh_shown:.1f} km")
    s4.metric("Scheduled breaks (count)", f"{tot_brks}")

    st.caption(
        f"Active selection: **Vehicle #{int(chosen)}** ({len(sel_obj.get('trip_ids') or [])} trips, "
        f"{float(sel_obj.get('drive_s', 0))/3600.0:.2f} h drive, {float(sel_obj.get('deadhead_km', 0.0)):.1f} km deadhead, "
        f"depot {sel_obj.get('depot_id') or '-'}) — open the **Duty sheet** tab for step-by-step CSV export, or click any bar below."
    )

    event = st.plotly_chart(
        fig,
        width="stretch",
        on_select="rerun",
        selection_mode="points",
        key=f"plan_gantt_{bundle['run_id']}",
    )
    # If user clicked a bar, sync selected_chain_id cleanly
    pts = getattr(getattr(event, "selection", None), "points", None) or []
    if pts:
        cdata = pts[0].get("customdata")
        if cdata and isinstance(cdata, list) and cdata[0] in chain_ids:
            clicked_id = int(cdata[0])
            if clicked_id != st.session_state.get("selected_chain_id"):
                st.session_state["selected_chain_id"] = clicked_id
                st.toast(f"Selected Vehicle #{clicked_id} for the Duty sheet tab.")

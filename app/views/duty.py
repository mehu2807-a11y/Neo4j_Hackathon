"""Duty sheet tab: per-vehicle step-by-step schedule table and CSV download."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from app.views import render_empty_state
from fleetkit.config import fmt_gtfs_time


def render_duty_tab(bundle: dict[str, Any] | None) -> None:
    """Render Tab 3 (Duty sheet) — selected vehicle step table + CSV downloads."""
    if not bundle:
        render_empty_state(
            "Duty sheet",
            "Run a timetable plan or load the demo run to inspect vehicle-by-vehicle duty sheets.",
            "duty",
        )
        return

    plan = bundle["plan"]
    chains = plan.get("chains") or []
    if not chains:
        st.warning("No vehicle chains in plan.")
        return

    route_of = {t["id"]: t["route_id"] for t in plan.get("trips", [])}
    chain_map = {int(c["id"]): c for c in chains}
    chain_ids = sorted(chain_map.keys())

    default_cid = st.session_state.get("selected_chain_id", chain_ids[0])
    if default_cid not in chain_map:
        default_cid = chain_ids[0]

    d_sort_col, d_sel_col, d_prev_col, d_next_col = st.columns([1.2, 2.2, 0.7, 0.7])
    with d_sort_col:
        duty_sort = st.selectbox(
            "Sort vehicle list by",
            ["Vehicle ID", "Highest deadhead (km)", "Shortest driving (h)", "Longest driving (h)"],
            key="duty_sort_order",
        )
    if duty_sort == "Highest deadhead (km)":
        ordered_ids = sorted(chain_ids, key=lambda cid: (-float(chain_map[cid].get("deadhead_km", 0.0)), cid))
    elif duty_sort == "Shortest driving (h)":
        ordered_ids = sorted(chain_ids, key=lambda cid: (int(chain_map[cid].get("drive_s", 0)), cid))
    elif duty_sort == "Longest driving (h)":
        ordered_ids = sorted(chain_ids, key=lambda cid: (-int(chain_map[cid].get("drive_s", 0)), cid))
    else:
        ordered_ids = chain_ids

    cur_pos = ordered_ids.index(default_cid) if default_cid in ordered_ids else 0
    with d_prev_col:
        st.write("")
        if st.button("< Prev", key=f"duty_prev_{bundle['run_id']}", width="stretch"):
            st.session_state["selected_chain_id"] = int(ordered_ids[(cur_pos - 1) % len(ordered_ids)])
            st.rerun()
    with d_next_col:
        st.write("")
        if st.button("Next >", key=f"duty_next_{bundle['run_id']}", width="stretch"):
            st.session_state["selected_chain_id"] = int(ordered_ids[(cur_pos + 1) % len(ordered_ids)])
            st.rerun()

    with d_sel_col:
        sel_cid = st.selectbox(
            "Select vehicle duty sheet",
            ordered_ids,
            index=ordered_ids.index(default_cid) if default_cid in ordered_ids else 0,
            format_func=lambda cid: (
                f"Vehicle #{cid} — depot {chain_map[cid].get('depot_id') or '-'} "
                f"({len(chain_map[cid].get('trip_ids') or [])} trips, {float(chain_map[cid].get('deadhead_km', 0.0)):.1f} km dh)"
            ),
            key="duty_vehicle_selector",
        )
    st.session_state["selected_chain_id"] = int(sel_cid)
    ch = chain_map[int(sel_cid)]

    # Compute exact shift peak streak and total distance against locked limits
    params = plan.get("params") or {}
    brk_len_s = int(params.get("break_len_s", 2700))
    max_brk_h = float(params.get("max_drive_before_break_s", 16200)) / 3600.0
    max_day_h = float(params.get("max_drive_day_s", 32400)) / 3600.0
    range_km = float(params.get("range_km", 400.0))
    since_s, peak_streak_s = 0, 0
    for it in ch["items"]:
        tp = str(it.get("type", ""))
        dur_it = max(0, int(it["end_s"]) - int(it["start_s"]))
        if tp == "break" and dur_it >= brk_len_s:
            since_s = 0
        elif tp == "charge":
            since_s = 0
        elif tp in ("pullout", "trip", "deadhead", "pullin"):
            since_s += dur_it
            peak_streak_s = max(peak_streak_s, since_s)
    tot_km_ch = float(ch.get("in_service_km", 0.0)) + float(ch.get("deadhead_km", 0.0))
    drv_h_ch = float(ch["drive_s"]) / 3600.0

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Depot", str(ch.get("depot_id") or "n/a"))
    m2.metric("Revenue trips (count)", f"{len(ch.get('trip_ids') or [])}")
    m3.metric("Drive time (hours)", f"{drv_h_ch:.2f} / {max_day_h:.1f} h")
    m4.metric("Peak streak (hours)", f"{peak_streak_s / 3600.0:.2f} / {max_brk_h:.1f} h")
    m5.metric("Distance (km)", f"{tot_km_ch:.1f} / {range_km:.0f} km")
    st.caption(
        f"Deadhead on Vehicle #{sel_cid}: **{float(ch['deadhead_km']):.2f} km** | "
        f"Break time: **{int(round(int(ch['break_s']) / 60.0))} min** | "
        f"Span: `{fmt_gtfs_time(int(ch['start_s']))}` -> `{fmt_gtfs_time(int(ch['end_s']))}`"
    )

    rows: list[dict[str, Any]] = []
    for step_idx, it in enumerate(ch["items"], start=1):
        tid = it.get("trip_id") or ""
        kind = str(it.get("type", ""))
        action_lbl = {
            "trip": "Revenue trip",
            "deadhead": "Empty run (deadhead)",
            "pullout": "Depot pull-out",
            "pullin": "Depot pull-in",
            "break": "Mandatory break",
            "charge": "Battery charge",
        }.get(kind, kind)
        dh_km = round(float(it.get("km", 0.0)), 3) if kind != "trip" else 0.0
        rev_km = round(float(it.get("km", 0.0)), 3) if kind == "trip" else 0.0
        rows.append(
            {
                "Step": step_idx,
                "Time (HH:MM:SS)": f"{fmt_gtfs_time(int(it['start_s']))} -> {fmt_gtfs_time(int(it['end_s']))}",
                "Duration (min)": round((int(it["end_s"]) - int(it["start_s"])) / 60.0, 1),
                "Action": action_lbl,
                "Stop (from -> to)": f"{it.get('from_stop') or '-'} -> {it.get('to_stop') or '-'}",
                "Route / Trip": (f"Route {route_of.get(tid, '')} ({tid})" if tid else "-"),
                "Revenue distance (km)": rev_km,
                "Deadhead (km)": dh_km,
            }
        )

    df = pd.DataFrame(rows)
    st.dataframe(df, width="stretch", hide_index=True)

    c1, c2 = st.columns(2)
    with c1:
        st.download_button(
            label=f"Download Vehicle #{sel_cid} duty (CSV)",
            data=df.to_csv(index=False),
            file_name=f"{bundle['run_id']}_vehicle_{sel_cid}.csv",
            mime="text/csv",
            width="stretch",
        )
    with c2:
        st.download_button(
            label="Download full fleet duty sheets (CSV)",
            data=bundle.get("duty_csv") or "",
            file_name=f"{bundle['run_id']}_duty_sheets.csv",
            mime="text/csv",
            width="stretch",
        )

"""Result tab: six headline KPIs, plain-language summary, two downloads, and optional setup."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from app.views import render_depots_and_costs_setup, render_empty_state


def render_result_tab(
    bundle: dict[str, Any] | None,
    active_feed_path: Path | None,
    active_date: str | None,
) -> None:
    """Render Tab 1 (Result) — zero charts on this tab."""
    if not bundle:
        render_empty_state(
            "Result",
            "Choose a GTFS zip feed and service date in the sidebar, then click Run plan (or load the precomputed Madison demo below).",
            "result",
        )
        with st.expander("Depots & cost assumptions (optional setup before running)", expanded=False):
            render_depots_and_costs_setup(active_feed_path, active_date)
        return

    m = bundle["metrics"]
    base_info = m.get("baseline") or {}
    v = int(m["chains"])
    lb = int(m["vehicles_lb"])
    gap = float(m["gap_pct"])
    published_groups = base_info.get("blocks", m.get("vehicles_block_id"))
    op_v = base_info.get("operator_vehicles")
    greedy_v = base_info.get("greedy_baseline_vehicles")
    dh_pct = float(m["deadhead_ratio"]) * 100.0
    spares = int(m["spares_p95"])

    k1, k2, k3, k4, k5, k6 = st.columns(6)
    k1.metric("Vehicles (count)", f"{v}")
    k2.metric(
        "Operator chained baseline (vehicles)",
        f"{op_v}" if op_v is not None else "n/a",
        delta=(f"{v - int(op_v):+d} vs chained blocks" if op_v is not None else None),
        delta_color="inverse" if op_v is not None else "off",
    )
    k3.metric("Lower bound (vehicles)", f"{lb}")
    k4.metric("Gap (%)", f"{gap:.2f}%")
    k5.metric("Deadhead ratio (%)", f"{dh_pct:.2f}%")
    k6.metric("Spares at p95 (vehicles)", f"{spares}")

    if op_v is not None:
        diff = int(op_v) - v
        word = "fewer" if diff >= 0 else "more"
        summary = (
            f"**{v} vehicles** run this timetable ({m.get('feed')} on {m.get('service_date')}), "
            f"**{abs(diff)} {word}** than the **{op_v}-vehicle** chained operator baseline "
            f"(computed by chaining {published_groups} published run groups under identical R1-R12 rules), "
            f"within **{max(0, v - lb)} vehicles** ({gap:.1f}%) of the proven lower bound ({lb})."
        )
    else:
        summary = (
            f"**{v} vehicles** run this timetable ({m.get('feed')} on {m.get('service_date')}; "
            f"no published block_id groups in feed), within **{max(0, v - lb)} vehicles** ({gap:.1f}%) "
            f"of the proven bound ({lb})."
        )
    st.markdown(summary)

    # Hero deterministic explanation card (all numbers read dynamically from metrics)
    sd = m.get("scenario_detail") or {}
    r_prices = sorted(
        list(sd.get("rule_price") or []),
        key=lambda r: (-int(r.get("cost_vehicles", 0)), str(r.get("rule", ""))),
    )
    top_r = r_prices[0] if r_prices else None
    g_info = m.get("graph") or {}
    arcs_st = int(g_info.get("arcs_store", (m.get("evidence") or {}).get("arcs", {}).get("arcs_kept", 0)))
    hero_lines = [
        f"**Why `{m.get('feed')}` on `{m.get('service_date')}` needs `{v}` vehicles (from `{m.get('trips_expanded')}` trips):**",
        f"- **Lower bound decomposition:** concurrency floor `{m.get('vehicles_lb_concurrency')}`, "
        f"R5+R6 driving-hours floor `{m.get('vehicles_lb_hours')}`, "
        f"uncapped path-cover `{m.get('vehicles_lb_cover')}` -> combined LB **`{lb}`** (`+{max(0, v - lb)}` gap = `{gap:.2f}%`).",
        f"- **Connected Relate context:** `{arcs_st:,}` stored `CAN_FOLLOW` edges (`source={g_info.get('source', 'relate')}`, pruning=`{g_info.get('pruning', 'none')}`).",
    ]
    if top_r and int(top_r.get("cost_vehicles", 0)) > 0:
        hero_lines.append(
            f"- **Hardest-binding rule:** **`{top_r['rule']}`** accounts for **`+{int(top_r['cost_vehicles'])} vehicles`** "
            f"(~USD **{int(top_r['cost_usd_per_year']):,}/yr**, illustrative using configurable assumptions); relaxing it drops fleet to `{top_r['vehicles_without_rule']}`."
        )
    elif top_r:
        hero_lines.append(
            "- **Binding constraint mix:** peak-hour concurrency and joint R5/R2 interactions dominate any single relaxed rule (`max single-rule delta = 0`)."
        )
    st.info("\n".join(hero_lines))

    # Plain baseline table (zero charts on Result tab)
    import pandas as _pd

    base_rows = [
        {"Method": "Proven lower bound", "Vehicles (count)": lb, "Note": "Mathematical floor under active constraints"},
        {"Method": "FleetKit fleet minimum", "Vehicles (count)": v, "Note": "Legal R1-R12 solution across all trips"},
    ]
    if op_v is not None:
        base_rows.append(
            {
                "Method": "Operator vehicles (chained block_id)",
                "Vehicles (count)": int(op_v),
                "Note": f"Chained {published_groups} published run groups under same rules (not raw group count)",
            }
        )
    if greedy_v is not None:
        base_rows.append({"Method": "Simple greedy baseline", "Vehicles (count)": int(greedy_v), "Note": "Chronological first-fit R4 pack"})
    st.dataframe(_pd.DataFrame(base_rows), width="stretch", hide_index=True)

    # Two download buttons (zero charts on this tab)
    import json

    d1, d2 = st.columns(2)
    with d1:
        st.download_button(
            label="Download plan (JSON)",
            data=json.dumps(bundle["plan"], indent=2),
            file_name=f"{bundle['run_id']}_plan.json",
            mime="application/json",
            width="stretch",
        )
    with d2:
        st.download_button(
            label="Download duty sheets (CSV)",
            data=bundle.get("duty_csv") or "",
            file_name=f"{bundle['run_id']}_duty_sheets.csv",
            mime="text/csv",
            width="stretch",
        )

    viol_count = m.get("rule_violations", "?")
    legality_txt = "PASS (0 violations)" if m.get("legal") else f"FAIL ({viol_count} violations)"
    band = m.get("band", "-")
    obj_j = m.get("objective_J", "-")
    solve_s = m.get("solve_s", "-")
    ev_mat = m.get("evaluation_matrix") or {}
    sav_usd = ev_mat.get("annual_vehicle_savings_usd")
    cost_meta = ((bundle.get("meta") or {}).get("cfg") or {}).get("cost") or {}
    vy = int(cost_meta.get("vehicle_year_usd", 300000))
    dh_r = float(cost_meta.get("driver_hour_usd", 35.0))
    fl_r = float(cost_meta.get("fuel_km_usd", 0.45))
    sav_str = (
        f" | Diff vs chained operator: **USD {int(sav_usd):,}/yr** "
        f"(illustrative, using configurable assumptions: ${vy:,}/veh-yr, ${dh_r:.0f}/driver-hr, ${fl_r:.2f}/km)"
        if sav_usd is not None and sav_usd != 0
        else ""
    )
    st.caption(
        f"Run ID: `{bundle['run_id']}` | Internal diagnostic Band: **{band}** (`score_v1 J = {obj_j}`, internal only) | "
        f"Solve time: `{solve_s} s` | Legality: **{legality_txt}** | Plan hash: `{str(m.get('plan_hash', ''))[:16]}`{sav_str}"
    )

    with st.expander("Compare with another saved run (table only)", expanded=False):
        from app.run_io import list_saved_runs, load_run_bundle

        other_ids = [rid for rid in list_saved_runs() if rid != bundle["run_id"]]
        if not other_ids:
            st.info("Run another date, feed, or rule policy to compare runs side by side here.")
        else:
            cmp_id = st.selectbox("Saved run to compare against", other_ids, key=f"cmp_run_{bundle['run_id']}")
            try:
                other = load_run_bundle(cmp_id)
                om = other["metrics"]
                ev_cur = m.get("evaluation_matrix") or {}
                ev_oth = om.get("evaluation_matrix") or {}
                import pandas as pd

                cmp_df = pd.DataFrame(
                    [
                        {
                            "Metric": "Vehicles (count)",
                            bundle["run_id"]: int(m["chains"]),
                            cmp_id: int(om["chains"]),
                            "Difference (current - other)": int(m["chains"]) - int(om["chains"]),
                        },
                        {
                            "Metric": "Lower bound (vehicles)",
                            bundle["run_id"]: int(m["vehicles_lb"]),
                            cmp_id: int(om["vehicles_lb"]),
                            "Difference (current - other)": int(m["vehicles_lb"]) - int(om["vehicles_lb"]),
                        },
                        {
                            "Metric": "Gap (%)",
                            bundle["run_id"]: float(m["gap_pct"]),
                            cmp_id: float(om["gap_pct"]),
                            "Difference (current - other)": round(float(m["gap_pct"]) - float(om["gap_pct"]), 2),
                        },
                        {
                            "Metric": "Deadhead ratio (%)",
                            bundle["run_id"]: round(float(m["deadhead_ratio"]) * 100.0, 2),
                            cmp_id: round(float(om["deadhead_ratio"]) * 100.0, 2),
                            "Difference (current - other)": round((float(m["deadhead_ratio"]) - float(om["deadhead_ratio"])) * 100.0, 2),
                        },
                        {
                            "Metric": "Score_v1 loss J (lower is better)",
                            bundle["run_id"]: float(m.get("objective_J", 0.0)),
                            cmp_id: float(om.get("objective_J", 0.0)),
                            "Difference (current - other)": round(float(m.get("objective_J", 0.0)) - float(om.get("objective_J", 0.0)), 3),
                        },
                        {
                            "Metric": "Annual operating cost (USD/yr — assumption)",
                            bundle["run_id"]: int(ev_cur.get("annual_operating_usd", 0)),
                            cmp_id: int(ev_oth.get("annual_operating_usd", 0)),
                            "Difference (current - other)": int(ev_cur.get("annual_operating_usd", 0)) - int(ev_oth.get("annual_operating_usd", 0)),
                        },
                    ]
                )
                st.dataframe(cmp_df, width="stretch", hide_index=True)
            except Exception as exc:
                st.warning(f"Could not compare run {cmp_id}: {exc}")

    with st.expander("Depots & cost assumptions (edit for next run)", expanded=False):
        render_depots_and_costs_setup(active_feed_path, active_date)

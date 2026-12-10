"""Rules tab: policy sliders with reset buttons, rule pricing table/chart, and relax & re-solve."""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from app.run_io import relax_rule_and_resolve
from app.views import render_empty_state

_RULE_DESCRIPTIONS = {
    "R2": "Start and end every vehicle chain at a depot",
    "R3": "Mandatory 45 min break after 4.5 h driving",
    "R5": "Maximum 9.0 h total driving in a day",
    "R7": "Vehicle fuel/battery range cap (400 km)",
    "R8": "Return to the same depot where day started",
}


def _policy_slider_row(
    label: str,
    state_key: str,
    default_val: Any,
    min_val: Any,
    max_val: Any,
    step: Any,
    help_text: str,
) -> None:
    if state_key not in st.session_state:
        st.session_state[state_key] = default_val
    c_sl, c_btn = st.columns([4, 1])
    with c_btn:
        st.write("")
        if st.button("Policy value", key=f"reset_{state_key}", help=f"Reset to policy value ({default_val})"):
            st.session_state[state_key] = default_val
            st.rerun()
    with c_sl:
        st.slider(
            f"{label} — Policy value",
            min_value=min_val,
            max_value=max_val,
            step=step,
            key=state_key,
            help=help_text,
        )


def render_rules_tab(bundle: dict[str, Any] | None) -> None:
    """Render Tab 4 (Rules): policy sliders + pricing table + chart + relax buttons."""
    with st.expander("Operating rules (policy values — apply on next Run plan)", expanded=(bundle is None)):
        st.caption(
            "These five controls are **policy values**, not solver settings. Changing them updates the "
            "policy applied when you click **Run plan** in the sidebar."
        )
        _policy_slider_row(
            "Minimum layover (seconds)",
            "rule_min_layover_s",
            300,
            0,
            900,
            30,
            "Going down allows tighter turnarounds (risking delay breaks under R6); going up adds vehicles.",
        )
        _policy_slider_row(
            "Maximum driving before a break (hours)",
            "rule_max_drive_before_break_h",
            4.5,
            4.0,
            5.5,
            0.25,
            "Going up reduces split shifts but exceeds standard driver break limits (R3); going down splits earlier.",
        )
        _policy_slider_row(
            "Break length (minutes)",
            "rule_break_len_min",
            45,
            30,
            60,
            5,
            "Going up gives more driver rest per break (R4) but disqualifies shorter layovers, increasing fleet needs.",
        )
        _policy_slider_row(
            "Maximum driving in a day (hours)",
            "rule_max_drive_day_h",
            9.0,
            8.0,
            10.0,
            0.5,
            "Going down forces extra buses to cover the daily schedule (R5); going up allows longer single-bus shifts.",
        )
        _policy_slider_row(
            "Vehicle range (km)",
            "rule_vehicle_range_km",
            400,
            150,
            600,
            10,
            "Going down cuts single-chain mileage and forces refuel/recharge splits (R7); going up eases range limits.",
        )

    if not bundle:
        render_empty_state(
            "Rules",
            "Run a plan first to price how many vehicles and USD/year each operating rule costs.",
            "rules",
        )
        return

    sd = bundle["metrics"].get("scenario_detail") or {}
    prices = sd.get("rule_price") or []
    if not prices:
        st.info("No rule pricing rows found in metrics.json for this run.")
        return

    rows = []
    for p in prices:
        rid = p["rule"]
        rows.append(
            {
                "Rule ID": rid,
                "Policy rule": _RULE_DESCRIPTIONS.get(rid, rid),
                "Vehicles with rule (vehicles)": int(bundle["metrics"]["chains"]),
                "Vehicles without rule (vehicles)": int(p["vehicles_without_rule"]),
                "Cost in vehicles (vehicles)": int(p["cost_vehicles"]),
                "Cost (USD/yr — illustrative, configurable assumption)": int(p["cost_usd_per_year"]),
            }
        )
    df = pd.DataFrame(rows)
    st.subheader("Rule pricing breakdown (one rule relaxed at a time)")
    st.caption("All USD estimates are illustrative, using configurable assumptions ($300,000/veh-yr default unless changed under Depots & cost assumptions).")
    st.dataframe(df, width="stretch", hide_index=True)

    c_chart = px.bar(
        df,
        x="Rule ID",
        y="Cost (USD/yr — illustrative, configurable assumption)",
        text="Cost in vehicles (vehicles)",
        color="Rule ID",
        title="Annual cost per operating rule (USD/year illustrative & vehicle count)",
        labels={
            "Rule ID": "Operating rule",
            "Cost (USD/yr — illustrative, configurable assumption)": "Annual cost (USD/yr, illustrative)",
        },
    )
    c_chart.update_traces(texttemplate="%{text} veh", textposition="outside")
    st.plotly_chart(c_chart, width="stretch")

    st.subheader("Interactive rule relaxation")
    relax_cache: dict[str, Any] = dict(bundle.get("rule_relaxations") or {})
    cols = st.columns(len(prices))
    for idx, p in enumerate(prices):
        rid = p["rule"]
        with cols[idx]:
            if st.button(f"Relax {rid} and re-solve", key=f"relax_btn_{bundle['run_id']}_{rid}", width="stretch"):
                try:
                    with st.spinner(f"Re-solving without rule {rid}..."):
                        rel_res = relax_rule_and_resolve(bundle, rid)
                    relax_cache[rid] = rel_res
                    st.cache_data.clear()
                    st.session_state["last_relaxed_rule"] = rel_res
                except Exception as exc:
                    st.error(f"Rule relaxation failed for {rid}: {exc}")

            rel = relax_cache.get(rid) or (
                st.session_state.get("last_relaxed_rule")
                if (st.session_state.get("last_relaxed_rule") or {}).get("rule") == rid
                else None
            )
            if rel:
                dv = int(rel["delta_vehicles"])
                sav = int(rel["savings_usd_year"])
                st.markdown(
                    f":red[**Delta ({rid} relaxed):** {dv:+d} vehicles | ${sav:,}/yr saved | "
                    f"deadhead {rel['deadhead_km']} km]"
                )
            else:
                dv0 = -int(p["cost_vehicles"])
                sav0 = int(p["cost_usd_per_year"])
                st.markdown(
                    f":red[**Baseline price ({rid}):** {dv0:+d} vehicles | ${sav0:,}/yr]"
                )

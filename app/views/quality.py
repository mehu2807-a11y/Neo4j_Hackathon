"""Quality tab: legality, coverage, bounds, ILP slice, robustness, solve timings, and advanced model settings."""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from app.views import render_empty_state


def _reset_advanced_defaults() -> None:
    st.session_state["adv_deadhead_speed_kmh"] = 24.0
    st.session_state["adv_deadhead_time_factor"] = 1.20
    st.session_state["adv_max_deadhead_min"] = 60
    st.session_state["adv_repair_policy"] = "split_first_break"
    st.session_state["adv_ilp_slice_routes"] = 4
    st.session_state["adv_ilp_time_limit_s"] = 60
    st.session_state["adv_n_sim"] = 200
    st.session_state["adv_seed"] = 42


def render_quality_tab(bundle: dict[str, Any] | None) -> None:
    """Render Tab 7 (Quality) plus Input 6 Advanced model settings expander."""
    with st.expander("Advanced model settings (for specialists — applied on next Run plan)", expanded=False):
        if st.button("Reset to defaults", key="btn_reset_advanced"):
            _reset_advanced_defaults()
            st.rerun()

        for k_def, v_def in (
            ("adv_deadhead_speed_kmh", 24.0),
            ("adv_deadhead_time_factor", 1.20),
            ("adv_max_deadhead_min", 60),
            ("adv_repair_policy", "split_first_break"),
            ("adv_ilp_slice_routes", 4),
            ("adv_ilp_time_limit_s", 60),
            ("adv_n_sim", 200),
            ("adv_seed", 42),
        ):
            if k_def not in st.session_state:
                st.session_state[k_def] = v_def

        a1, a2, a3, a4 = st.columns(4)
        with a1:
            st.number_input(
                "Deadhead speed (km/h)",
                min_value=5.0,
                max_value=80.0,
                step=1.0,
                key="adv_deadhead_speed_kmh",
            )
            st.number_input(
                "Time factor on empty runs (multiplier)",
                min_value=1.0,
                max_value=2.5,
                step=0.05,
                key="adv_deadhead_time_factor",
            )
        with a2:
            st.number_input(
                "Max empty run (minutes)",
                min_value=5,
                max_value=120,
                step=5,
                key="adv_max_deadhead_min",
            )
            policies = ["split_first_break", "split_longest", "lp_guided"]
            if st.session_state.get("adv_repair_policy") not in policies:
                st.session_state["adv_repair_policy"] = "split_first_break"
            st.selectbox(
                "Repair policy (heuristic)",
                policies,
                key="adv_repair_policy",
            )
        with a3:
            st.number_input(
                "ILP slice size (routes)",
                min_value=1,
                max_value=12,
                step=1,
                key="adv_ilp_slice_routes",
            )
            st.number_input(
                "ILP time limit (seconds)",
                min_value=5,
                max_value=300,
                step=5,
                key="adv_ilp_time_limit_s",
            )
        with a4:
            st.number_input(
                "Delay simulation runs (count)",
                min_value=20,
                max_value=2000,
                step=50,
                key="adv_n_sim",
            )
            st.number_input(
                "Delay simulation seed (integer)",
                min_value=0,
                max_value=100000,
                step=1,
                key="adv_seed",
            )

    if not bundle:
        render_empty_state(
            "Quality",
            "Run a plan first to verify rule legality, 100% trip coverage, mathematical bounds, and solver timings.",
            "quality",
        )
        return

    m = bundle["metrics"]
    ev = m.get("evidence") or {}
    bound = ev.get("bound") or {}
    sl = ev.get("slice") or {}
    rob = ev.get("robust") or {}

    viol = int(m.get("rule_violations", 0))
    uncov = int(m.get("uncovered_trips", 0))
    tot_tr = int(m.get("trips_expanded", 1))
    cov_pct = ((tot_tr - uncov) / max(1, tot_tr)) * 100.0

    q1, q2, q3, q4 = st.columns(4)
    q1.metric("Legality violations (count)", f"{viol}", delta="PASS (0)" if viol == 0 else "FAIL")
    q2.metric("Trip coverage (%)", f"{cov_pct:.2f}%", delta=f"{uncov} uncovered")
    q3.metric("ILP slice gap (%)", f"{float(m.get('ilp_gap_pct', 0.0)):.2f}%")
    q4.metric("Broken chains under delay (%)", f"{float(m.get('broken_chain_pct', 0.0)):.2f}%")

    run_warns = m.get("warnings") or []
    if run_warns:
        st.warning("Pipeline warnings logged during this run:")
        for w in run_warns:
            st.caption(f"- {w}")

    checks_df = pd.DataFrame(
        [
            {"Check": "Hard-rule violations (R1–R12)", "Measured": f"{viol} violations", "Target": "0", "Verdict": "PASS" if viol == 0 else "FAIL"},
            {"Check": "Timetable coverage", "Measured": f"{cov_pct:.2f}% ({m['trips_covered']}/{tot_tr} trips)", "Target": "100.0%", "Verdict": "PASS" if uncov == 0 else "FAIL"},
            {"Check": "Duplicated trips", "Measured": f"{int(m.get('duplicated_trips', 0))}", "Target": "0", "Verdict": "PASS" if int(m.get("duplicated_trips", 0)) == 0 else "FAIL"},
            {"Check": "Determinism across runs", "Measured": f"{m.get('deterministic')}", "Target": "True", "Verdict": "PASS" if m.get("deterministic") else "FAIL"},
            {"Check": "Internal diagnostic band (§12.4)", "Measured": f"Band {m.get('band')} (J={m.get('objective_J')})", "Target": "Internal tuning metric", "Verdict": "PASS" if m.get("band") != "Fail" else "Check gap"},
        ]
    )
    st.subheader("Verification checklist")
    st.dataframe(checks_df, width="stretch", hide_index=True)

    c_left, c_right = st.columns(2)
    with c_left:
        st.subheader("Lower-bound arithmetic")
        min_dh_h = bound.get("min_total_drive_hours")
        r5_label = f"R5+R6+R2 driving-hours floor ({min_dh_h} min h)" if min_dh_h is not None else "R5 driving-hours floor"
        b_df = pd.DataFrame(
            [
                {"Bound component": "Peak concurrency + depot entry", "Vehicles (count)": int(bound.get("lb_concurrency", m.get("vehicles_lb_concurrency", 0)))},
                {"Bound component": r5_label, "Vehicles (count)": int(bound.get("lb_hours", m.get("vehicles_lb_hours", 0)))},
                {"Bound component": "Uncapped path-cover matching", "Vehicles (count)": int(bound.get("lb_cover", m.get("vehicles_lb_cover", 0)))},
                {"Bound component": "Proven maximum lower bound (LB)", "Vehicles (count)": int(m["vehicles_lb"])},
            ]
        )
        st.dataframe(b_df, width="stretch", hide_index=True)

    with c_right:
        st.subheader("ILP slice, robustness & solve times")
        s_df = pd.DataFrame(
            [
                {"Metric": "ILP slice routes / trips", "Value": f"{sl.get('routes', '-')} / {m.get('ilp_slice_trips', 0)} trips"},
                {"Metric": "ILP vehicles vs bound", "Value": f"{m.get('ilp_vehicles', 0)} vs {m.get('ilp_bound', 0)} ({sl.get('status', '-')})"},
                {"Metric": "Delay simulation", "Value": f"{rob.get('n_sim', 200)} runs (seed={rob.get('seed', 42)}), spares_p95={m.get('spares_p95', 0)}"},
                {"Metric": "Graph / solve time (seconds)", "Value": f"{m.get('graph_s', 0)} s graph / {m.get('solve_s', 0)} s solve"},
                {"Metric": "Flow agreement (SSP vs assignment)", "Value": f"{m.get('flow_chains_ssp')} vs {m.get('flow_chains_assignment')} (agree={m.get('two_solvers_agree')})"},
            ]
        )
        st.dataframe(s_df, width="stretch", hide_index=True)

    if m.get("ilp_slices"):
        st.subheader("Exact CP-SAT slice checks")
        st.caption(
            "Gap = heuristic vehicles on the slice vs CP-SAT's proven bound on the same slice. "
            "Only the first slice is hinted with the plan. A slice never proves the whole day; "
            "the whole-day claim rests on the lower bound."
        )
        st.dataframe(pd.DataFrame(m["ilp_slices"]), width="stretch", hide_index=True)
        if m.get("exactness_statement"):
            st.info(m["exactness_statement"])

    loss_dec = m.get("loss_breakdown") or {}
    ev_mat = m.get("evaluation_matrix") or {}
    if loss_dec or ev_mat:
        l_col, e_col = st.columns(2)
        with l_col:
            if loss_dec:
                st.subheader(f"Internal tuning diagnostic loss (score_v1 J = {loss_dec.get('total_J', m.get('objective_J'))})")
                loss_rows = [
                    {"Term": "Fleet gap (weight 40)", "Contribution": float(loss_dec.get("fleet_term", 0.0))},
                    {"Term": "Deadhead ratio (weight 10)", "Contribution": float(loss_dec.get("deadhead_term", 0.0))},
                    {"Term": "Spares p95 robustness (weight 8)", "Contribution": float(loss_dec.get("robustness_term", 0.0))},
                    {"Term": "Latency > 30s (weight 2)", "Contribution": float(loss_dec.get("time_term", 0.0))},
                    {"Term": "Legality gate penalty (200)", "Contribution": float(loss_dec.get("gate_penalty", 0.0))},
                ]
                ldf = pd.DataFrame(loss_rows)
                fig_l = px.bar(
                    ldf,
                    x="Contribution",
                    y="Term",
                    orientation="h",
                    text="Contribution",
                    title="Loss term decomposition (lower is better)",
                )
                fig_l.update_layout(height=280, margin=dict(l=10, r=10, t=36, b=10))
                st.plotly_chart(fig_l, width="stretch", key=f"qual_loss_chart_{bundle['run_id']}")
        with e_col:
            if ev_mat:
                st.subheader("Operational & cost evaluation matrix")
                e_df = pd.DataFrame(
                    [
                        {"Metric": "Mean / Median shift (hours)", "Value": f"{ev_mat.get('mean_chain_drive_hours')} h / {ev_mat.get('median_chain_drive_hours')} h (IQR {ev_mat.get('drive_hours_iqr')} h)"},
                        {"Metric": "Daily R5 driving cap use (%)", "Value": f"{ev_mat.get('driving_cap_use_pct')}%"},
                        {"Metric": "Annual operating cost (USD/yr — illustrative, assumption)", "Value": f"${int(ev_mat.get('annual_operating_usd', 0)):,} (fleet ${int(ev_mat.get('annual_vehicle_usd', 0)):,})"},
                        {"Metric": "Driver & fuel breakdown (USD/yr — illustrative, assumption)", "Value": f"Driver ${int(ev_mat.get('annual_driver_usd', 0)):,} / Fuel ${int(ev_mat.get('annual_fuel_usd', 0)):,}"},
                        {"Metric": "Vehicle cost diff vs chained operator (USD/yr — illustrative)", "Value": f"${int(ev_mat.get('annual_vehicle_savings_usd', 0)):,}"},
                        {"Metric": "CO2 proxy (kg/day — 1.15 kg/km)", "Value": f"{ev_mat.get('co2_proxy_kg_day')} kg/day ({ev_mat.get('total_km_day')} total km)"},
                    ]
                )
                st.dataframe(e_df, width="stretch", hide_index=True)

    gap_v = float(m.get("gap_pct", 0.0))
    dh_pct_v = float(m.get("deadhead_ratio", 0.0)) * 100.0
    solve_v = float(m.get("solve_s", 0.0))
    ilp_v = float(m.get("ilp_gap_pct", 0.0))
    with st.expander("Band A readiness scorecard (§12.4 thresholds vs measured)", expanded=False):
        ba_df = pd.DataFrame(
            [
                {"Criterion": "Hard legality (R1–R12, 0 uncovered)", "Measured": f"{viol} violations", "Band A limit": "0 violations", "Delta": "MEETS" if viol == 0 and uncov == 0 else "FAIL"},
                {"Criterion": "Optimality gap vs bound (%)", "Measured": f"{gap_v:.2f}%", "Band A limit": "<= 5.00%", "Delta": "MEETS" if gap_v <= 5.0 else f"{gap_v - 5.0:+.2f} pp above"},
                {"Criterion": "Deadhead ratio (%)", "Measured": f"{dh_pct_v:.2f}%", "Band A limit": "<= 10.00%", "Delta": "MEETS" if dh_pct_v <= 10.0 else f"{dh_pct_v - 10.0:+.2f} pp above"},
                {"Criterion": "ILP slice gap (%)", "Measured": f"{ilp_v:.2f}%", "Band A limit": "<= 3.00%", "Delta": "MEETS" if ilp_v <= 3.0 else f"{ilp_v - 3.0:+.2f} pp above"},
                {"Criterion": "Solve latency (seconds)", "Measured": f"{solve_v:.2f} s", "Band A limit": "<= 120.0 s", "Delta": "MEETS" if solve_v <= 120.0 else f"{solve_v - 120.0:+.2f} s above"},
                {"Criterion": "Determinism across runs", "Measured": f"{m.get('deterministic')}", "Band A limit": "True", "Delta": "MEETS" if m.get("deterministic") else "FAIL"},
            ]
        )
        st.dataframe(ba_df, width="stretch", hide_index=True)

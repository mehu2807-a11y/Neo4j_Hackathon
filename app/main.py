"""FleetKit Streamlit web application (Parts 1, 2, and 3)."""

from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path
from typing import Any

_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import streamlit as st

st.set_page_config(page_title="FleetKit", layout="wide")

from app.run_io import (
    ROOT_DIR,
    build_ui_config,
    cached_inspect_gtfs_zip,
    cached_trip_count_for_date,
    ensure_demo_run,
    execute_fleetkit_run,
    list_available_feeds,
    list_saved_runs,
    load_run_bundle,
    save_uploaded_zip,
)
from app.views.baseline import render_baseline_tab
from app.views.context import render_context_tab
from app.views.coverage import render_coverage_tab
from app.views.duty import render_duty_tab
from app.views.plan import render_plan_tab
from app.views.quality import render_quality_tab
from app.views.report import render_report_tab
from app.views.result import render_result_tab
from app.views.rules import render_rules_tab
from app.views.scenarios import render_scenarios_tab

_QUESTIONS = [
    "How many vehicles do I need? (fleet minimum)",
    "What does each rule cost? (rule pricing)",
    "What if we lose k vehicles? (cut k)",
    "What if we close a depot? (depot closed)",
    "Can electric buses do this? (range and charge window)",
    "Where is the service missing? (new route suggestion)",
]


def _init_defaults() -> None:
    try:
        from fleetkit.config import load_config as _load_cfg

        _base_cfg = _load_cfg(ROOT_DIR / "config.yaml")
    except Exception:
        _base_cfg = {}
    _m_cfg = _base_cfg.get("model", {})
    _e_cfg = _base_cfg.get("electric", {})
    _s_cfg = _base_cfg.get("scenario", {})
    _r_cfg = _base_cfg.get("rules", {})
    _c_cfg = _base_cfg.get("cost", {})
    _sim_cfg = _base_cfg.get("sim", {})
    defaults: dict[str, Any] = {
        "rule_min_layover_s": int(_r_cfg.get("min_layover_s", 300)),
        "rule_max_drive_before_break_h": round(float(_r_cfg.get("max_drive_before_break_s", 16200)) / 3600.0, 2),
        "rule_break_len_min": int(round(float(_r_cfg.get("break_len_s", 2700)) / 60.0)),
        "rule_max_drive_day_h": round(float(_r_cfg.get("max_drive_day_s", 32400)) / 3600.0, 2),
        "rule_vehicle_range_km": int(round(float(_r_cfg.get("vehicle_range_km", 400)))),
        "cost_use_custom": False,
        "cost_vehicle_year_usd": int(_c_cfg.get("vehicle_year_usd", 300000)),
        "cost_driver_hour_usd": float(_c_cfg.get("driver_hour_usd", 35.0)),
        "cost_fuel_km_usd": float(_c_cfg.get("fuel_km_usd", 0.45)),
        "adv_deadhead_speed_kmh": float(_m_cfg.get("deadhead_speed_kmh", 24.0)),
        "adv_deadhead_time_factor": float(_m_cfg.get("time_factor", 1.20)),
        "adv_max_deadhead_min": int(round(float(_m_cfg.get("max_deadhead_s", 3600)) / 60.0)),
        "adv_repair_policy": str(_m_cfg.get("repair_policy", "split_first_break")),
        "adv_ilp_slice_routes": int(_m_cfg.get("ilp_slice_routes", 4)),
        "adv_ilp_time_limit_s": int(_m_cfg.get("ilp_time_limit_s", 60)),
        "adv_n_sim": int(_sim_cfg.get("n_sim", 200)),
        "adv_seed": int(_sim_cfg.get("seed", 42)),
        "sc_cut_k": int(_s_cfg.get("cut_k", 5)),
        "sc_closed_depot": str(_s_cfg.get("closed_depot", "auto")),
        "sc_electric_range_km": int(round(float(_e_cfg.get("range_km", 220)))),
        "sc_electric_charge_min": int(_e_cfg.get("charge_min", 60)),
        "cov_walk_radius_m": 400,
        "cov_stop_spacing_m": 400,
        "cov_budget_vehicles": 5,
        "cov_max_routes": 3,
        "cov_headway_min": 15,
        "cov_speed_kmh": 20,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _maybe_load_demo_mode() -> None:
    if st.session_state.get("_demo_checked"):
        return
    st.session_state["_demo_checked"] = True
    is_demo = (
        "--demo" in sys.argv
        or os.environ.get("DEMO", "").strip() == "1"
        or st.query_params.get("demo") == "1"
    )
    if not is_demo:
        return
    try:
        demo_id = ensure_demo_run()
        if demo_id and not st.session_state.get("active_run_id"):
            st.session_state["active_run_id"] = demo_id
    except Exception:
        # Guarded: fall back cleanly to empty state
        st.session_state["active_run_id"] = None


def _inject_ui_theme() -> None:
    st.markdown(
        """
        <style>
        div[data-testid="stMetric"] {
            background: rgba(15, 23, 42, 0.03);
            border: 1px solid rgba(148, 163, 184, 0.28);
            border-radius: 10px;
            padding: 10px 14px;
        }
        .fk-badge-bar {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin: 4px 0 10px 0;
        }
        .fk-pill {
            display: inline-block;
            padding: 3px 10px;
            border-radius: 999px;
            font-size: 0.82rem;
            font-weight: 500;
            background: rgba(37, 99, 235, 0.09);
            border: 1px solid rgba(37, 99, 235, 0.25);
        }
        .fk-pill-ok {
            background: rgba(16, 185, 129, 0.11);
            border-color: rgba(16, 185, 129, 0.32);
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    _init_defaults()
    _maybe_load_demo_mode()
    _inject_ui_theme()

    st.title("FleetKit — Bus Fleet Sizing, Rule Pricing & Route Coverage")
    st.caption(
        "Estimate minimum vehicles, legal duty sheets, policy rule costs, resilience scenarios, and missing service corridors from GTFS."
    )
    st.markdown(
        '<div class="fk-badge-bar">'
        '<span class="fk-pill">Planner: Result · Plan · Duty sheet</span>'
        '<span class="fk-pill">Finance Officer: Rules · Scenarios</span>'
        '<span class="fk-pill">Analyst / Councillor: Coverage &amp; New Routes · Report</span>'
        '</div>',
        unsafe_allow_html=True,
    )

    active_feed_path: Path | None = None
    active_feed_info: dict[str, Any] | None = None
    active_date_str: str | None = None
    feed_error: str | None = None
    question = _QUESTIONS[0]

    with st.sidebar:
        st.header("Run setup")

        # Saved runs browser (Rule 5)
        saved_runs = list_saved_runs()
        cur_id = st.session_state.get("active_run_id")
        run_options = ["(Select a saved run)"] + saved_runs
        if cur_id and cur_id in saved_runs:
            def_idx = saved_runs.index(cur_id) + 1
        else:
            def_idx = 0
        picked_saved = st.selectbox(
            "Saved runs (runs/<run_id>/)",
            run_options,
            index=def_idx,
            key="sidebar_saved_run_select",
        )
        if picked_saved != "(Select a saved run)" and picked_saved != cur_id:
            st.session_state["active_run_id"] = picked_saved
            st.rerun()

        st.divider()
        st.subheader("1. Timetable (GTFS zip)")
        repo_feeds = list_available_feeds()
        feed_names = [p.name for p in repo_feeds]

        up_zip = st.file_uploader(
            "Upload GTFS .zip (or choose repo feed below)",
            type=["zip"],
            key="sidebar_gtfs_upload",
        )
        if up_zip is not None:
            try:
                active_feed_path = save_uploaded_zip(up_zip.getvalue(), up_zip.name)
            except Exception as exc:
                feed_error = f"Could not read uploaded zip ({up_zip.name}): {exc}"
        elif repo_feeds:
            picked_name = st.selectbox(
                "Or pick feed from data/feeds/",
                feed_names,
                index=0,
                key="sidebar_repo_feed",
            )
            active_feed_path = next((p for p in repo_feeds if p.name == picked_name), repo_feeds[0])
        else:
            st.info("No GTFS feeds in data/feeds/. Upload a GTFS .zip above.")

        if active_feed_path and active_feed_path.exists() and not feed_error:
            try:
                active_feed_info = cached_inspect_gtfs_zip(
                    str(active_feed_path), active_feed_path.stat().st_mtime
                )
            except Exception as exc:
                feed_error = str(exc)

        if feed_error:
            st.error(f"Invalid GTFS zip: {feed_error}")
            active_feed_info = None
        elif active_feed_info:
            st.success(
                f"**{active_feed_info['feed_name']}**\n\n"
                f"- Version: `{active_feed_info['version']}`\n"
                f"- Licence: {active_feed_info['licence']}\n"
                f"- Trips (raw): `{active_feed_info['trip_count']:,}` | Stops: `{active_feed_info['stop_count']:,}`\n"
                f"- Dates: `{active_feed_info['min_date']}` to `{active_feed_info['max_date']}`"
            )

        st.subheader("2. Service day")
        if active_feed_info:
            min_d = dt.date.fromisoformat(active_feed_info["min_date"])
            max_d = dt.date.fromisoformat(active_feed_info["max_date"])
            samples = active_feed_info.get("sample_dates") or {}

            day_label = st.radio(
                "Day type (sets service date)",
                ["Weekday", "Saturday", "Sunday"],
                horizontal=True,
                key="sidebar_day_type",
            )
            dt_key = day_label.lower()
            feed_sig = f"{active_feed_path}:{dt_key}"
            if st.session_state.get("_last_day_sig") != feed_sig:
                chosen_s = samples.get(dt_key) or active_feed_info["min_date"]
                st.session_state["sidebar_date_picker"] = dt.date.fromisoformat(chosen_s)
                st.session_state["_last_day_sig"] = feed_sig

            picked_d = st.date_input(
                "Service date (YYYY-MM-DD)",
                min_value=min_d,
                max_value=max_d,
                key="sidebar_date_picker",
            )
            active_date_str = picked_d.isoformat()
            try:
                n_day_trips = cached_trip_count_for_date(
                    str(active_feed_path), active_date_str, active_feed_path.stat().st_mtime
                )
                st.info(f"Active trips on `{active_date_str}` ({day_label}): **{n_day_trips:,} trips**")
            except Exception as exc:
                st.error(f"Could not count trips on {active_date_str}: {exc}")
        else:
            st.caption("Load a valid GTFS feed to unlock the date range picker.")

        st.subheader("3. Question")
        question = st.radio(
            "What decision are you exploring?",
            _QUESTIONS,
            key="sidebar_question",
        )
        if "lose k vehicles" in question:
            st.number_input(
                "Vehicles removed k (vehicles)",
                min_value=1,
                max_value=50,
                step=1,
                key="sc_cut_k",
            )
        elif "close a depot" in question:
            d_opts = [str(r.get("id", "D1")) for r in (st.session_state.get("depots_rows") or [])] or ["auto"]
            st.selectbox("Depot to close (id)", d_opts, key="sc_closed_depot")
        elif "electric buses" in question:
            st.number_input(
                "Electric range (km)", min_value=80, max_value=600, step=10, key="sc_electric_range_km"
            )
            st.number_input(
                "Charge window (minutes)", min_value=10, max_value=180, step=5, key="sc_electric_charge_min"
            )

        with st.form("run_form"):
            submitted = st.form_submit_button(
                "Run plan",
                type="primary",
                width="stretch",
                disabled=(active_feed_info is None or active_date_str is None),
            )

    if submitted and active_feed_path and active_date_str:
        cfg = build_ui_config(
            rules_ui={
                "min_layover_s": st.session_state["rule_min_layover_s"],
                "max_drive_before_break_h": st.session_state["rule_max_drive_before_break_h"],
                "break_len_min": st.session_state["rule_break_len_min"],
                "max_drive_day_h": st.session_state["rule_max_drive_day_h"],
                "vehicle_range_km": st.session_state["rule_vehicle_range_km"],
            },
            costs_ui={
                "vehicle_year_usd": st.session_state["cost_vehicle_year_usd"],
                "driver_hour_usd": st.session_state["cost_driver_hour_usd"],
                "fuel_km_usd": st.session_state["cost_fuel_km_usd"],
            },
            advanced_ui={
                "deadhead_speed_kmh": st.session_state["adv_deadhead_speed_kmh"],
                "deadhead_time_factor": st.session_state["adv_deadhead_time_factor"],
                "max_deadhead_min": st.session_state["adv_max_deadhead_min"],
                "repair_policy": st.session_state["adv_repair_policy"],
                "ilp_slice_routes": st.session_state["adv_ilp_slice_routes"],
                "ilp_time_limit_s": st.session_state["adv_ilp_time_limit_s"],
                "n_sim": st.session_state["adv_n_sim"],
                "seed": st.session_state["adv_seed"],
            },
            scenario_ui={
                "cut_k_vehicles": st.session_state["sc_cut_k"],
                "closed_depot": st.session_state["sc_closed_depot"],
                "electric_range_km": st.session_state["sc_electric_range_km"],
                "electric_charge_min": st.session_state["sc_electric_charge_min"],
            },
            depots_rows=st.session_state.get("depots_rows") or [],
        )
        cov_params = {
            "walk_radius_m": st.session_state["cov_walk_radius_m"],
            "stop_spacing_m": st.session_state["cov_stop_spacing_m"],
            "budget_vehicles": st.session_state["cov_budget_vehicles"],
            "max_routes": st.session_state["cov_max_routes"],
            "headway_min": st.session_state["cov_headway_min"],
            "speed_kmh": st.session_state["cov_speed_kmh"],
        }

        with st.status("Running FleetKit...", expanded=True) as status_box:
            def _progress(step_name: str, msg: str) -> None:
                status_box.write(f"**[{step_name}]** {msg}")

            out_run = execute_fleetkit_run(
                feed_path=active_feed_path,
                date_str=active_date_str,
                cfg=cfg,
                coverage_params=cov_params,
                question=question,
                progress_cb=_progress,
            )
            if out_run["ok"]:
                status_box.update(label=f"Completed run {out_run['run_id']}", state="complete", expanded=False)
                st.session_state["active_run_id"] = out_run["run_id"]
                st.cache_data.clear()
                st.rerun()
            else:
                status_box.update(label=f"Failed at step '{out_run['step']}'", state="error", expanded=True)
                rules_txt = ", ".join(out_run.get("rule_ids") or []) or "none reported"
                st.error(
                    f"Pipeline step `{out_run['step']}` failed (rules involved: {rules_txt}): {out_run['error']}"
                )
                with st.expander("Log tail"):
                    st.code(out_run.get("log_tail") or out_run["error"])

    # Load active run from disk via cached readers (never solves on redraw)
    active_bundle: dict[str, Any] | None = None
    active_run_id = st.session_state.get("active_run_id")
    if active_run_id:
        try:
            active_bundle = load_run_bundle(active_run_id)
        except Exception as exc:
            st.error(f"Could not load run `{active_run_id}` from disk: {exc}")
            active_bundle = None

    _tab_guide = {
        _QUESTIONS[0]: ("Result", "Headline KPIs, operator baseline comparison, and proven lower bound"),
        _QUESTIONS[1]: ("Rules", "Rule pricing table and 1-click relax-and-re-solve toggles"),
        _QUESTIONS[2]: ("Scenarios", "Fleet cut impact table and trip rescue rate"),
        _QUESTIONS[3]: ("Scenarios", "Depot closure comparison and map of chains that grew"),
        _QUESTIONS[4]: ("Scenarios", "Battery range fit and opportunity charging inserts"),
        _QUESTIONS[5]: ("Coverage and new routes", "Demand coverage map, greedy corridors, and guarded add-to-plan"),
    }
    _gtab, _gdesc = _tab_guide.get(question, ("Result", "Headline KPIs and downloads"))
    st.caption(f"Focus tab for your selected question -> **{_gtab}** ({_gdesc})")

    tabs = st.tabs(
        [
            "Result",
            "Baseline audit",
            "Connected Context",
            "Plan",
            "Duty sheet",
            "Rules",
            "Scenarios",
            "Coverage and new routes",
            "Quality",
            "Report",
        ]
    )

    with tabs[0]:
        render_result_tab(active_bundle, active_feed_path, active_date_str)
    with tabs[1]:
        render_baseline_tab(active_bundle)
    with tabs[2]:
        render_context_tab(active_bundle)
    with tabs[3]:
        render_plan_tab(active_bundle)
    with tabs[4]:
        render_duty_tab(active_bundle)
    with tabs[5]:
        render_rules_tab(active_bundle)
    with tabs[6]:
        render_scenarios_tab(active_bundle)
    with tabs[7]:
        render_coverage_tab(active_bundle)
    with tabs[8]:
        render_quality_tab(active_bundle)
    with tabs[9]:
        render_report_tab(active_bundle)


if __name__ == "__main__":
    main()

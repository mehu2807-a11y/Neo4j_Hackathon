"""Streamlit AppTest verification for FleetKit multi-tab UI and error handling (Part 5 #6)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from streamlit.testing.v1 import AppTest

from app.run_io import DEMO_RUN_ID, ROOT_DIR, ensure_demo_run


def _find_demo_metrics() -> dict:
    demo_id = ensure_demo_run()
    assert demo_id == DEMO_RUN_ID
    m_path = ROOT_DIR / "runs" / DEMO_RUN_ID / "metrics.json"
    assert m_path.exists()
    return json.loads(m_path.read_text(encoding="utf-8"))


def test_app_demo_mode_multi_tabs_and_metrics(monkeypatch):
    """Demo mode loads precomputed run cleanly across Result, Duty sheet, Rules, Coverage, Quality, Report."""
    metrics = _find_demo_metrics()
    monkeypatch.setenv("DEMO", "1")

    at = AppTest.from_file(str(ROOT_DIR / "app" / "main.py"), default_timeout=30)
    at.run()

    assert not at.exception, f"Unexpected exceptions: {[e.value for e in at.exception]}"
    assert len(at.tabs) == 10
    assert [t.label for t in at.tabs] == [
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

    # Tab 1: Result (six headline KPIs match metrics.json)
    m_labels = {m.label: m.value for m in at.metric}
    assert m_labels["Vehicles (count)"] == str(metrics["chains"])
    assert m_labels["Lower bound (vehicles)"] == str(metrics["vehicles_lb"])
    assert m_labels["Gap (%)"] == f"{float(metrics['gap_pct']):.2f}%"
    assert m_labels["Deadhead ratio (%)"] == f"{float(metrics['deadhead_ratio']) * 100.0:.2f}%"
    assert m_labels["Spares at p95 (vehicles)"] == str(metrics["spares_p95"])

    # Tab 3: Duty sheet (selector + steps dataframe rendered)
    duty_sel = [sb for sb in at.selectbox if sb.key == "duty_vehicle_selector"]
    assert len(duty_sel) == 1
    assert len(at.dataframe) >= 4

    # Tab 4: Rules (5 policy sliders + relax buttons)
    slider_keys = {sl.key for sl in at.slider}
    assert {
        "rule_min_layover_s",
        "rule_max_drive_before_break_h",
        "rule_break_len_min",
        "rule_max_drive_day_h",
        "rule_vehicle_range_km",
    }.issubset(slider_keys)
    btn_labels = {b.label for b in at.button}
    assert "Relax R2 and re-solve" in btn_labels

    # Tab 3 (Connected Context): live Relate node/edge metrics and Cypher expanders rendered
    assert "Total graph nodes" in m_labels
    assert "Total graph edges" in m_labels
    assert "Graph-only verification" in "\n".join(s.value for s in at.subheader)

    # No raw Cypher MATCH/CREATE/RETURN strings inside UI modules
    for ui_py in (ROOT_DIR / "app").rglob("*.py"):
        ui_txt = ui_py.read_text(encoding="utf-8")
        assert "MATCH (" not in ui_txt, f"Raw Cypher found in UI module {ui_py}"

    # Tab 6: Coverage and new routes (honesty notice + proxy warning when proxy)
    warning_texts = "\n".join(w.value for w in at.warning)
    assert "optimal only within generated candidate corridors" in warning_texts
    assert "Headway is a choice" in warning_texts
    # Either measured population (labelled with its source) or a loudly flagged proxy; never unlabelled.
    error_texts = "\n".join(e.value for e in at.error)
    caption_texts = "\n".join(c.value for c in at.caption)
    assert ("Demand is a proxy" in error_texts) or ("Demand: residents" in caption_texts)


def test_app_empty_state_and_question_controls(monkeypatch):
    """Empty state guides user without errors and exposes the 6 radio questions."""
    monkeypatch.delenv("DEMO", raising=False)
    monkeypatch.setattr("app.run_io.ensure_demo_run", lambda: None)

    at = AppTest.from_file(str(ROOT_DIR / "app" / "main.py"), default_timeout=25)
    at.run()

    assert not at.exception
    info_texts = "\n".join(i.value for i in at.info)
    assert "Choose a GTFS zip feed" in info_texts
    assert "active trips on" in info_texts.lower()

    q_radio = [r for r in at.sidebar.radio if r.key == "sidebar_question"]
    assert len(q_radio) == 1
    assert len(q_radio[0].options) == 6


def test_app_bad_zip_shows_clean_error_without_traceback(tmp_path: Path, monkeypatch):
    """A corrupt non-zip or incomplete GTFS zip refuses cleanly via st.error, never a traceback."""
    monkeypatch.delenv("DEMO", raising=False)
    monkeypatch.setattr("app.run_io.ensure_demo_run", lambda: None)

    feed_dir = tmp_path / "feeds"
    feed_dir.mkdir()
    bad_zip = feed_dir / "corrupt.zip"
    bad_zip.write_bytes(b"definitely not a valid gtfs archive")

    monkeypatch.setattr("app.run_io.FEEDS_DIR", feed_dir)
    at = AppTest.from_file(str(ROOT_DIR / "app" / "main.py"), default_timeout=20)
    at.run()

    assert not at.exception
    assert len(at.error) >= 1
    combined_err = "\n".join(e.value for e in at.error)
    assert "Invalid GTFS zip" in combined_err
    assert "Traceback" not in combined_err

    # Replace with an incomplete zip missing stop_times.txt -> clear error naming missing table
    bad_zip.unlink()
    incomplete_zip = feed_dir / "missing_stop_times.zip"
    with zipfile.ZipFile(incomplete_zip, "w") as zf:
        zf.writestr("agency.txt", "agency_id,agency_name,agency_timezone\nA,Test,UTC\n")
        zf.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\nS1,Stop 1,43.0,-89.4\n")
        zf.writestr("routes.txt", "route_id,route_short_name,route_type\nR1,1,3\n")
        zf.writestr("trips.txt", "route_id,service_id,trip_id\nR1,WK,T1\n")

    at2 = AppTest.from_file(str(ROOT_DIR / "app" / "main.py"), default_timeout=20)
    at2.run()

    assert not at2.exception
    assert len(at2.error) >= 1
    combined_err2 = "\n".join(e.value for e in at2.error)
    assert "stop_times.txt" in combined_err2
    assert "Traceback" not in combined_err2

"""Report tab: rendered Markdown audit report and download button."""

from __future__ import annotations

from typing import Any

import streamlit as st

from app.views import render_empty_state


def render_report_tab(bundle: dict[str, Any] | None) -> None:
    """Render Tab 8 (Report) — rendered Markdown report + download."""
    if not bundle:
        render_empty_state(
            "Report",
            "Run a timetable plan first (or load the demo run) to generate and download the full Markdown audit report.",
            "report",
        )
        return

    md = bundle.get("report_md") or ""
    if not md:
        st.warning("No report.md found in this run directory.")
        return

    st.download_button(
        label="Download report (Markdown)",
        data=md,
        file_name=f"{bundle['run_id']}_report.md",
        mime="text/markdown",
    )
    st.divider()
    st.markdown(md)

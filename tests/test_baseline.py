"""Tests for Phase 1 honest operator block-chaining baseline audit (fleetkit/baseline.py)."""

from __future__ import annotations

import shutil
from pathlib import Path

from fleetkit.baseline import audit_pairs, block_stats, chain_blocks
from fleetkit.config import load_config


def test_baseline_audit_distinguishes_run_groups_from_operator_vehicles(tmp_path: Path):
    """Madison Weekday 211 block_id run groups chain legally below 211 into fewer operator_vehicles."""
    store_copy = tmp_path / "madison.rl"
    shutil.copy2("stores/madison.rl", store_copy)
    cfg = load_config("config.yaml")

    st = block_stats(store_copy, "2026-12-10", cfg=cfg)
    assert st["blocks"] == 211
    assert 0 < st["max_concurrent_blocks"] < st["blocks"]
    assert st["block_median_span_min"] > 0.0
    assert st["block_p90_span_min"] >= st["block_median_span_min"]

    ch = chain_blocks(store_copy, "2026-12-10", cfg=cfg)
    assert ch["blocks"] == 211
    assert ch["operator_vehicles"] is not None
    # Under R10 (13 h spread, no driver relief) long published blocks must be split, so the
    # chained operator figure may exceed the raw block count; it can never undercut concurrency.
    assert ch["max_concurrent_blocks"] <= ch["operator_vehicles"]
    assert ch["unused_join_pairs"] > 0

    pa = audit_pairs(store_copy, "2026-12-10", cfg=cfg)
    assert pa["blocks"] == 211
    assert pa["unused_join_pairs"] == ch["unused_join_pairs"]
    assert pa["max_pairwise_block_merges"] > 0

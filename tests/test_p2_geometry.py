"""Phase P2 tests: trip geometry (F04) and deadhead model + 20-pair check (F05)."""

from __future__ import annotations

from pathlib import Path

from fleetkit.config import load_config
from fleetkit.ingest import load_gtfs_zip
from fleetkit.model import build_context, deadhead_evidence_pairs, deadhead_seconds, format_deadhead_table

MADISON_ZIP = Path("data/feeds/madison.zip")


def test_p2_geometry_and_deadhead_20_pairs():
    cfg = load_config()
    data = load_gtfs_zip(MADISON_ZIP, "2026-12-10", cfg=cfg)
    g = data.geometry_check
    assert g["sample"] == 50
    # Shape distance vs haversine over shape coordinates is well under 5% on average
    assert g["mean_abs_diff_vs_shape_haversine_pct"] <= 5.0

    ctx = build_context(
        data.feed_id,
        data.service_date,
        data.day_type,
        data.trips,
        data.stops,
        data.depots,
        cfg,
    )
    # Check deadhead_seconds formula directly: 12 km at 24 km/h * 1.2 = 2160s
    assert deadhead_seconds(12.0, cfg) == 2160

    # Same-name platform pair check (Madison has 620 such pairs within 0.5 km)
    same_name_pairs = list(zip(*ctx.same_name.nonzero()))
    assert len(same_name_pairs) > 0
    a, b = int(same_name_pairs[0][0]), int(same_name_pairs[0][1])
    assert ctx.dh_s[a, b] == cfg["rules"]["transfer_stop_s"]

    pairs = deadhead_evidence_pairs(ctx, count=20)
    assert len(pairs) == 20
    for p in pairs:
        assert p["needed_s"] == p["deadhead_s"] + cfg["rules"]["min_layover_s"] + cfg["rules"]["recovery_s"]  # R6 + R11
        if p["possible"]:
            assert p["gap_s"] >= p["needed_s"]
            assert p["deadhead_s"] <= cfg["model"]["max_deadhead_s"]
    table = format_deadhead_table(pairs)
    print("\n" + table)
    assert table.count("\n") == 21

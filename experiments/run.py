"""Experiment runner CLI wrapper (spec §15)."""

from __future__ import annotations

import argparse
import sys

from fleetkit.config import load_config
from fleetkit.pipeline import run_experiment


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run FleetKit evaluation experiment")
    parser.add_argument("--feeds", required=True, help="Comma-separated feed names or zip paths")
    parser.add_argument("--dates", required=True, help="Comma-separated YYYY-MM-DD service dates")
    parser.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    parser.add_argument("--out", required=True, help="Output experiment directory")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    feeds = [x.strip() for x in args.feeds.split(",") if x.strip()]
    dates = [x.strip() for x in args.dates.split(",") if x.strip()]
    res = run_experiment(feeds=feeds, dates=dates, cfg=cfg, out_dir=args.out)
    for m in res["runs"]:
        print(
            f"[experiment] {m['run_id']}: V={m['chains']} LB={m['vehicles_lb']} gap={m['gap_pct']}% "
            f"band={m['band']} J={m['objective_J']} legal={m['legal']}"
        )
    if res["failures"]:
        print("[experiment] failures:", res["failures"], file=sys.stderr)
    return 0 if res["all_legal"] else 4


if __name__ == "__main__":
    raise SystemExit(main())

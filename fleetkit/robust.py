"""Seeded lognormal delay robustness simulation (spec §9.8, F17, T07)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

from fleetkit.bound import concurrency_sweep
from fleetkit.config import load_config


def simulate(plan: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """Run n_sim Monte Carlo delay trials using a fixed seed and report spares_p95."""
    sim_cfg = cfg["sim"]
    mu = float(sim_cfg["delay_mu"])
    sigma = float(sim_cfg["delay_sigma"])
    n_sim = int(sim_cfg["n_sim"])
    seed = int(sim_cfg["seed"])
    pct = int(cfg["rules"]["spare_percentile"])

    # Flatten inter-trip connections into contiguous NumPy arrays for vectorized evaluation
    slacks_list: list[int] = []
    sts_list: list[int] = []
    ens_list: list[int] = []
    chain_ids_list: list[int] = []
    n_chains = len(plan["chains"])
    for ci, ch in enumerate(plan["chains"]):
        items = ch["items"]
        last_trip_idx = -1
        for i, it in enumerate(items):
            if it["type"] != "trip":
                continue
            if last_trip_idx >= 0:
                in_pos = int(items[last_trip_idx]["end_s"])
                for j in range(last_trip_idx + 1, i):
                    in_pos = max(in_pos, int(items[j]["end_s"]))
                slacks_list.append(int(it["start_s"]) - in_pos)
                sts_list.append(int(it["start_s"]))
                ens_list.append(int(it["end_s"]))
                chain_ids_list.append(ci)
            last_trip_idx = i

    total_conns = len(slacks_list)
    slack_arr = np.array(slacks_list, dtype=np.float64)
    st_arr = np.array(sts_list, dtype=np.int64)
    en_arr = np.array(ens_list, dtype=np.int64)
    cid_arr = np.array(chain_ids_list, dtype=np.int32)

    rng = np.random.Generator(np.random.PCG64(seed))
    spares_list: list[int] = []
    broken_pct_sum = 0.0

    for _ in range(n_sim):
        if total_conns == 0:
            spares_list.append(0)
            continue
        broken = np.exp(mu + sigma * rng.standard_normal(total_conns)) > slack_arr
        if not np.any(broken):
            spares_list.append(0)
            continue
        broken_cids = cid_arr[broken]
        broken_chains = int(np.unique(broken_cids).size) if broken_cids.size else 0
        if n_chains > 0:
            broken_pct_sum += (broken_chains / n_chains) * 100.0
        bst = st_arr[broken]
        ben = en_arr[broken]
        k = int(bst.size)
        # Encode -1 end before +1 start at identical second via 2*t vs 2*t + 1
        events = np.empty(2 * k, dtype=np.int64)
        events[:k] = bst * 2 + 1
        events[k:] = ben * 2
        order = np.argsort(events, kind="mergesort")
        deltas = np.where(order < k, 1, -1)
        spares_list.append(int(np.cumsum(deltas).max()))

    spares_sorted = sorted(spares_list)
    p_idx = min(len(spares_sorted) - 1, max(0, int(np.ceil((pct / 100.0) * len(spares_sorted))) - 1)) if spares_sorted else 0
    spares_p95 = int(spares_sorted[p_idx]) if spares_sorted else 0

    return {
        "spares_p95": spares_p95,
        "spares_mean": round(sum(spares_list) / max(1, len(spares_list)), 3),
        "broken_chain_pct": round(broken_pct_sum / max(1, n_sim), 3),
        "n_sim": n_sim,
        "seed": seed,
        "delay_mu": mu,
        "delay_sigma": sigma,
        "connections": total_conns,
        "note": "delay model is an assumed lognormal distribution (not calibrated on AVL data)",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fleetkit-robust", description="Robustness delay simulator")
    parser.add_argument("--plan", required=True, help="Path to plan.json")
    parser.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    parser.add_argument("--out", required=True, help="Path to write robust.json")
    args = parser.parse_args(argv)

    plan_path = Path(args.plan)
    if not plan_path.exists():
        print(f"ERROR: plan file not found: {plan_path}", file=sys.stderr)
        return 3
    cfg = load_config(args.config)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    res = simulate(plan, cfg)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

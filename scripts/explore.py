"""Interactive read-only exploration script running curated cypher/ queries on a Relate store copy."""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from fleetkit.graph import open_store
from fleetkit.graphrepo import execute_named, get_graph_stats

ROOT = Path(__file__).resolve().parent.parent


def explore_store(store_path: Path, date_str: str = "2026-12-10") -> None:
    if not store_path.exists():
        raise FileNotFoundError(f"Relate store not found: {store_path}")

    with tempfile.TemporaryDirectory(prefix="fk_explore_") as td:
        tmp_rl = Path(td) / store_path.name
        shutil.copy2(store_path, tmp_rl)
        db = open_store(tmp_rl)
        try:
            stats = get_graph_stats(db)
            print(f"Store: {store_path} | Nodes={stats['total_nodes']} | Relationships={stats['total_relationships']}")
            print("Node labels:", stats["node_counts"])
            print("Relationship types:", stats["relationship_counts"])

            showcase = [
                ("service_day_context", {"date": date_str}),
                ("fleet_size", {"scenario": "fleet_min"}),
                ("binding_rule", {}),
                ("coverage", {}),
                ("scenario_comparison", {}),
                ("worst_deadheads", {}),
                ("longest_chains", {}),
            ]
            for name, params in showcase:
                rows, meta = execute_named(db, name, params)
                print(f"\n--- {meta['cypher_name']} (rows={meta['row_count']}, {meta['query_s']*1000:.1f} ms) ---")
                for row in rows[:5]:
                    print(" ", row)
        finally:
            db.close()


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else (ROOT / "stores" / "madison.rl")
    dt_arg = sys.argv[2] if len(sys.argv) > 2 else "2026-12-10"
    explore_store(target, date_str=dt_arg)

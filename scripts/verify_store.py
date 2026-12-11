"""Verify every committed Relate .rl store cleanly via live Cypher graph queries (read-only on store copy)."""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from fleetkit.graph import open_store
from fleetkit.graphrepo import get_graph_stats, verify_graph_invariants

ROOT = Path(__file__).resolve().parent.parent


def verify_store_file(store_path: Path) -> bool:
    if not store_path.exists():
        print(f"[verify_store] MISSING: {store_path}", file=sys.stderr)
        return False

    sz_mb = store_path.stat().st_size / 1048576.0
    print(f"\n=== Relate Store: {store_path.name} ({sz_mb:.2f} MB) ===")
    if sz_mb >= 100.0:
        print(f"  [ERROR] exceeds GitHub 100 MB per-file limit: {sz_mb:.2f} MB", file=sys.stderr)
        return False

    # Always inspect an isolated temporary copy so verification never alters committed binaries
    with tempfile.TemporaryDirectory(prefix="fk_vstore_") as td:
        tmp_rl = Path(td) / store_path.name
        shutil.copy2(store_path, tmp_rl)
        db = open_store(tmp_rl)
        try:
            stats = get_graph_stats(db)
            print(f"  Nodes ({stats['total_nodes']}): {stats['node_counts']}")
            print(f"  Relationships ({stats['total_relationships']}): {stats['relationship_counts']}")
            print(f"  Scenarios: {len(stats['scenarios'])}")

            ok_all = True
            for sd in stats["service_days"]:
                dt = str(sd["date"])
                inv = verify_graph_invariants(db, dt, scenario="fleet_min")
                print(
                    f"  Date {dt} ({sd['day_type']}, trips={sd['total_trips']}, uncovered={sd['uncovered_trips']}): "
                    f"invariants_ok={inv['ok']}"
                )
                for chk in inv["checks"]:
                    print(f"    - {chk['check']} [{chk['cypher']}]: violations={chk['violations']} ({'PASS' if chk['pass'] else 'FAIL'})")
                ok_all &= inv["ok"]
                # CAN_FOLLOW semantics re-derived from Trip times alone: next start >= end + deadhead + turn margin (R6 + R11)
                ctx_rows = db.execute(
                    "MATCH (sd:ServiceDay {date: $d}) RETURN sd.turn_margin_s AS turn, sd.model_version AS mv", {"d": dt}
                ).fetchall()
                turn = ctx_rows[0]["turn"] if ctx_rows else None
                if turn is None:
                    print("    - can_follow_semantics: ServiceDay.turn_margin_s missing (store built before model_version 2) (FAIL)")
                    ok_all = False
                else:
                    bad = db.execute(
                        "MATCH (a:Trip {service_date: $d})-[r:CAN_FOLLOW]->(b:Trip {service_date: $d}) "
                        "WHERE b.start_s - a.end_s < r.deadhead_s + $turn OR r.slack_s < 0 RETURN count(r) AS bad",
                        {"d": dt, "turn": int(turn)},
                    ).fetchall()[0]["bad"]
                    print(
                        f"    - can_follow_semantics (start_b >= end_a + deadhead + {turn}s, model_version {ctx_rows[0]['mv']}): "
                        f"violations={bad} ({'PASS' if bad == 0 else 'FAIL'})"
                    )
                    ok_all &= bad == 0
            return ok_all
        finally:
            db.close()


def main(argv: list[str] | None = None) -> int:
    targets = [Path(a) for a in (argv or [])]
    if not targets:
        targets = sorted((ROOT / "stores").glob("*.rl"))
    if not targets:
        print("No .rl stores found under stores/", file=sys.stderr)
        return 1
    ok = True
    for st in targets:
        ok &= verify_store_file(st)
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

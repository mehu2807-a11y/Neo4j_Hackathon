"""Print the terminal side of each demo beat (DEMO_SCRIPT.md) from real artifacts.

Usage: python scripts/demo_beats.py [beat]   beat in {baseline, store, why, scenario, all}
Reads results/madison-2026-12-10/metrics.json and queries a temp copy of stores/madison.rl,
so nothing on screen is typed in by hand.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fleetkit.agent import ask_store  # noqa: E402
from fleetkit.graph import open_store  # noqa: E402
from fleetkit.graphrepo import execute_named, get_graph_stats  # noqa: E402

RUN = ROOT / "results" / "madison-2026-12-10" / "metrics.json"
DATE = "2026-12-10"


def _m() -> dict:
    return json.loads(RUN.read_text(encoding="utf-8"))


def beat_baseline() -> None:
    m = _m()
    b = m["baseline"]
    print("== Baseline audit (Madison weekday) ==")
    print(f"published block_id run groups : {b['blocks']}  (not vehicles)")
    print(f"max groups running at once    : {b['max_concurrent_blocks']}")
    print(f"groups chained under R1-R12   : {b['operator_vehicles']}")
    print(f"FleetKit legal fleet          : {m['chains']}  (lower bound {m['vehicles_lb']}, gap {m['gap_pct']}%)")


def _with_store(fn) -> None:
    with tempfile.TemporaryDirectory(prefix="fk_demo_") as td:
        rl = Path(td) / "madison.rl"
        shutil.copy2(ROOT / "stores" / "madison.rl", rl)
        db = open_store(rl)
        try:
            fn(db)
        finally:
            db.close()


def beat_store() -> None:
    def run(db) -> None:
        st = get_graph_stats(db)
        print("== Relate store stores/madison.rl ==")
        print("nodes:", st["node_counts"])
        print("relationships:", st["relationship_counts"])
        q = "MATCH (:Trip {service_date: $d})-[r:CAN_FOLLOW]->() RETURN count(r) AS can_follow"
        print("\ncypher>", q)
        print(db.execute(q, {"d": DATE}).fetchall())

    _with_store(run)


def beat_why() -> None:
    def run(db) -> None:
        print("== Why N buses / which rule binds ==")
        for qn in ("Why does the weekday plan need this many vehicles?", "Which rule costs the most vehicles?"):
            out = ask_store(db, qn, date_str=DATE)
            print(f"\nQ: {qn}\nCypher file: {out.get('cypher_name')}\nA: {out.get('answer')}")
        rows, _ = execute_named(db, "trip_successors", {"date": DATE, "trip_id": _first_trip(db)})
        print("\nCAN_FOLLOW successors of the first trip of chain 1 (deadhead_s, slack):")
        for r in rows[:5]:
            print("  ", r)

    _with_store(run)


def _first_trip(db) -> str:
    rows = db.execute(
        "MATCH (c:Chain {service_date: $d, scenario: 'fleet_min'})-[k:CONTAINS]->(t:Trip) "
        "RETURN t.id AS id ORDER BY c.id, k.seq LIMIT 1",
        {"d": DATE},
    ).fetchall()
    return rows[0]["id"] if rows else ""


def beat_scenario() -> None:
    def run(db) -> None:
        print("== Scenarios stored in the graph ==")
        rows, _ = execute_named(db, "scenario_comparison", {})
        for r in rows:
            print("  ", r)
        out = ask_store(db, "What happens if Depot D2 closes?", date_str=DATE)
        print(f"\nQ: What happens if Depot D2 closes?\nCypher:\n{out.get('cypher')}\nA: {out.get('answer')}")

    _with_store(run)


BEATS = {"baseline": beat_baseline, "store": beat_store, "why": beat_why, "scenario": beat_scenario}

if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    for name, fn in BEATS.items():
        if which in ("all", name):
            fn()
            print()

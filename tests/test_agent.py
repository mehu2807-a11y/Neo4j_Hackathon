"""Phase 6 tests for deterministic Cypher question router, read-only guard, and `fleetkit ask` CLI."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from fleetkit.agent import ask_store, execute_readonly_cypher, validate_readonly_cypher
from fleetkit.cli import main as cli_main
from fleetkit.graph import open_store


def _copy_store(tmp_path: Path) -> Path:
    src = Path("stores/madison.rl")
    if not src.exists():
        pytest.skip("stores/madison.rl not present")
    dst = tmp_path / "mad_agent.rl"
    shutil.copy2(src, dst)
    return dst


def test_agent_three_example_questions_and_unsupported(tmp_path: Path):
    """Router answers weekday fleet size, hardest rule cost, and depot closure cleanly with Cypher & evidence IDs."""
    rl = _copy_store(tmp_path)
    db = open_store(rl)
    try:
        # 1. Why does the weekday plan need N vehicles?
        q1 = ask_store(db, "Why does the weekday plan need 152 vehicles?", date_str="2026-12-10")
        assert q1["supported"] is True
        assert q1["intent"] == "fleet_size"
        assert "cypher" in q1 and "MATCH" in q1["cypher"]
        assert q1["parameters"]["date"] == "2026-12-10"
        assert q1["row_count"] > 0
        assert len(q1["evidence_ids"]) > 0
        assert "1,704" in q1["answer"] or "1704" in q1["answer"]

        # 2. Which rule costs the most vehicles?
        q2 = ask_store(db, "Which rule costs the most vehicles?", date_str="2026-12-10")
        assert q2["supported"] is True
        assert q2["intent"] == "rule_cost"
        assert "binding_rule" in q2["cypher_name"]
        assert q2["rows"]
        assert "R" in q2["answer"]

        # 3. What happens if Depot D2 closes?
        q3 = ask_store(db, "What happens if Depot D2 closes?", date_str="2026-12-10")
        assert q3["supported"] is True
        assert q3["intent"] == "depot_closure"
        assert q3["parameters"]["depot_id"] == "D2"
        assert "DEPOT_ACCESS" in q3["cypher"]
        assert "D2" in q3["answer"]

        # 4. Unsupported off-topic question -> explicit honest boundary
        q4 = ask_store(db, "What will the weather be like next Tuesday?", date_str="2026-12-10")
        assert q4["supported"] is False
        assert q4["row_count"] == 0
        assert "outside the supported deterministic Cypher templates" in q4["answer"]
    finally:
        db.close()


def test_agent_readonly_guard_rejects_write_clauses(tmp_path: Path):
    """Read-only guard rejects CREATE, MERGE, DELETE, SET, REMOVE, DROP statements."""
    rl = _copy_store(tmp_path)
    db = open_store(rl)
    try:
        for bad in (
            "CREATE (:Trip {id: 'EVIL'})",
            "MATCH (t:Trip) SET t.id = 'HACK'",
            "MATCH (n) DETACH DELETE n",
            "MERGE (:Rule {id: 'R99'})",
        ):
            with pytest.raises(ValueError, match="rejected"):
                validate_readonly_cypher(db, bad)
            with pytest.raises(ValueError, match="rejected"):
                execute_readonly_cypher(db, bad)

        good = execute_readonly_cypher(db, "MATCH (d:Depot) RETURN d.id AS id, d.name AS name ORDER BY d.id")
        assert good["row_count"] >= 1
        assert good["rows"][0]["id"] in ("D1", "D2", "D_CENTER")
    finally:
        db.close()


def test_cli_ask_returns_valid_json(tmp_path: Path, capsys):
    rl = _copy_store(tmp_path)
    rc = cli_main(["ask", "Which rule costs the most vehicles?", "--store", str(rl), "--date", "2026-12-10"])
    assert rc == 0
    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    assert parsed["supported"] is True
    assert parsed["intent"] == "rule_cost"

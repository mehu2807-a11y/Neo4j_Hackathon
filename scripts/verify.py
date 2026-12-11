"""Unified FleetKit verification runner (`make verify` and `scripts/verify.sh`).

Runs:
1. Full pytest suite (covering acceptance gates T01-T16, phase unit tests, coverage tests, and Streamlit AppTest).
2. Fresh validation/smoke `fleetkit experiment` check (isolated temp output unless `--write-results` passed).
3. Documentation metric sync check (`scripts/sync_docs.py --check`, once present).
Prints one summary line per gate and exits non-zero on any failure.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(cmd: list[str], label: str) -> bool:
    proc = subprocess.run(cmd, cwd=str(ROOT), text=True, capture_output=True)
    ok = proc.returncode == 0
    status = "PASS" if ok else f"FAIL(rc={proc.returncode})"
    print(f"[verify] {label:<24} {status}")
    if not ok:
        if proc.stdout:
            print(proc.stdout[-2000:], file=sys.stderr)
        if proc.stderr:
            print(proc.stderr[-2000:], file=sys.stderr)
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run FleetKit full verification gate suite")
    parser.add_argument("--skip-experiment", action="store_true", help="Skip fresh experiment smoke run")
    parser.add_argument("--out-exp", default=None, help="Directory for fresh experiment verification output")
    args = parser.parse_args(argv)

    py = sys.executable
    all_ok = True

    import hashlib

    def _store_digest() -> dict[str, str]:
        out = {}
        for p in sorted((ROOT / "stores").glob("*.rl")):
            h = hashlib.sha256()
            with p.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            out[p.name] = h.hexdigest()
        return out

    stores_before = _store_digest()

    # 1. Acceptance suite T01-T16
    ok_acc = _run([py, "-m", "pytest", "-q", "tests/test_acceptance.py"], "pytest_acceptance")
    all_ok &= ok_acc
    sum_path = ROOT / "results" / "tests" / "summary.json"
    if sum_path.exists():
        summary = json.loads(sum_path.read_text(encoding="utf-8"))
        for row in summary.get("results", []):
            gate_ok = bool(row.get("pass"))
            all_ok &= gate_ok
            print(f"[gate]   {row['id']:<6} {'PASS' if gate_ok else 'FAIL':<6} {row.get('detail', '')}")
    else:
        print("[gate]   summary.json MISSING -> FAIL")
        all_ok = False

    # 2. Phase unit tests, hardening tests, baseline tests, graph repo, agent, coverage, and Streamlit AppTest suite
    for label, path in [
        ("pytest_unit_phases", "tests/test_p*.py"),
        ("pytest_baseline", "tests/test_baseline.py"),
        ("pytest_hardening", "tests/test_hardening_*.py"),
        ("pytest_graph_repo", "tests/test_graph_repo.py"),
        ("pytest_agent", "tests/test_agent.py"),
        ("pytest_coverage", "tests/test_coverage.py"),
        ("pytest_app", "tests/test_app.py"),
        ("pytest_rules_determinism", "tests/test_determinism_rules.py"),
    ]:
        targets = [str(p) for p in sorted((ROOT / "tests").glob(Path(path).name))]
        if targets:
            all_ok &= _run([py, "-m", "pytest", "-q", *targets], label)

    # 2b. Verify committed Relate stores with live Cypher invariant checks (uses isolated temp copy)
    vstore_script = ROOT / "scripts" / "verify_store.py"
    if vstore_script.exists():
        all_ok &= _run([py, str(vstore_script)], "verify_relate_stores")

    # 3. Fresh fleetkit experiment run (never clobbers committed results/ unless requested)
    if not args.skip_experiment:
        with tempfile.TemporaryDirectory(prefix="fk_verify_exp_") as tmpdir:
            out_dir = args.out_exp or tmpdir
            ok_exp = _run(
                [
                    py,
                    "-m",
                    "fleetkit.cli",
                    "experiment",
                    "--feeds",
                    "madison",
                    "--dates",
                    "2026-12-10",
                    "--config",
                    "config.yaml",
                    "--out",
                    str(out_dir),
                    "--store-dir",
                    str(Path(tmpdir) / "stores"),
                    "--results-root",
                    str(Path(tmpdir) / "results"),
                ],
                "fresh_experiment_wk",
            )
            all_ok &= ok_exp
            m_path = Path(out_dir) / "metrics.json"
            if ok_exp and m_path.exists():
                m_runs = json.loads(m_path.read_text(encoding="utf-8")).get("runs", [])
                if not m_runs or not bool(m_runs[0].get("legal")):
                    print("[gate]   fresh_exp legal check FAILED")
                    all_ok = False

    # 4. Doc-sync verification once scripts/sync_docs.py exists
    sync_script = ROOT / "scripts" / "sync_docs.py"
    if sync_script.exists():
        all_ok &= _run([py, str(sync_script), "--check"], "doc_sync_check")

    # 4b. Committed stores must be byte-identical after every gate above
    stores_after = _store_digest()
    if stores_after != stores_before:
        print("[verify] committed_stores_unchanged FAIL (a gate modified stores/*.rl)")
        all_ok = False
    else:
        print("[verify] committed_stores_unchanged PASS")

    # 5. Stale claim guard outside pre-hardening archives and audit logs
    banned = ("0.632", "63.2%", "17.7M", "-59 ", "capacity_utilisation_pct")
    stale_hits: list[str] = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.suffix not in (".py", ".md", ".yaml", ".cypher", ".sh"):
            continue
        rel = p.relative_to(ROOT).as_posix()
        if (
            rel.startswith(("results/", "stores/", "runs/", ".venv/", ".pytest_cache/", ".git/"))
            or rel in ("AUDIT.md", "docs/FIXPLAN.md", "docs/REVIEW.md", "scripts/verify.py")
        ):
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for tok in banned:
            if tok in txt:
                stale_hits.append(f"{rel}: {tok!r}")
    if stale_hits:
        print(f"[verify] stale_claim_guard        FAIL ({'; '.join(stale_hits[:8])})")
        all_ok = False
    else:
        print("[verify] stale_claim_guard        PASS")

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

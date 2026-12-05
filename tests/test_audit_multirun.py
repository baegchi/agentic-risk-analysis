"""Multi-run audit: consecutive runs each append exactly one JSONL trace."""
import json
from pathlib import Path

from src.graph import run_analysis

DB = Path(__file__).resolve().parent.parent / "data" / "portfolio.duckdb"
POLICY_DIR = Path(__file__).resolve().parent.parent / "data" / "policies"


def test_two_runs_append_two_traces(tmp_path):
    audit = tmp_path / "audit_trace.jsonl"
    run_analysis("Summarize Q4 sector risk concentrations", None, DB, POLICY_DIR, audit)
    run_analysis("What is the Q3 exposure-to-limit utilization vs cap?", "Q3", DB, POLICY_DIR, audit)
    lines = audit.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    first, second = (json.loads(line) for line in lines)
    assert first["quarter"] == "Q4" and second["quarter"] == "Q3"
    assert all(r["verification_status"] == "PASSED" for r in (first, second))
    assert all(r["sql_queries"] for r in (first, second))
    assert first["timestamp"] <= second["timestamp"]

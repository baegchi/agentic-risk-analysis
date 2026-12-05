"""End-to-end: full graph run passes verification and writes a JSONL audit trace."""
import json
from pathlib import Path

from src.graph import run_analysis

DB = Path(__file__).resolve().parent.parent / "data" / "portfolio.duckdb"
POLICY_DIR = Path(__file__).resolve().parent.parent / "data" / "policies"


def test_end_to_end_passes_and_audits(tmp_path):
    audit = tmp_path / "audit_trace.jsonl"
    final = run_analysis(
        "Summarize Q4 sector risk concentrations and delinquency spikes",
        None, DB, POLICY_DIR, audit,
    )
    assert final["verification_status"] == "PASSED"
    assert final["quarter"] == "Q4"
    assert "v2" in final["policy_version_cited"]
    assert audit.exists()
    rec = json.loads(audit.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert rec["verification_status"] == "PASSED"
    assert rec["policy_version_cited"] == final["policy_version_cited"]
    assert len(rec["sql_queries"]) >= 3

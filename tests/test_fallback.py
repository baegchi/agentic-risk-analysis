"""Fallback refusal: drafter must refuse (not hallucinate) when evidence is missing."""
from src.graph import commentary_drafter
from src.verify import verify_commentary


def test_refusal_on_empty_metrics():
    out = commentary_drafter({"metrics": {}, "policy_thresholds": {}, "policy_version_cited": "none"})
    assert out["draft"]["refusal"] is True
    assert out["draft"]["numbers_cited"] == []
    assert "REFUSAL" in out["draft_text"]


def test_refusal_on_missing_policy():
    from pathlib import Path

    from src.tools_sql import run_planned_queries

    DB = Path(__file__).resolve().parent.parent / "data" / "portfolio.duckdb"
    metrics = run_planned_queries(["summary"], "Q4", DB)
    out = commentary_drafter({"metrics": metrics, "policy_thresholds": {}, "policy_version_cited": "none"})
    assert out["draft"]["refusal"] is True
    assert "policy" in (out["draft"]["refusal_reason"] or "").lower()


def test_refusal_passes_verification_without_numbers():
    out = commentary_drafter({"metrics": {}, "policy_thresholds": {}, "policy_version_cited": "none"})
    passed, mismatches = verify_commentary(out["draft_text"], {}, {})
    assert passed is True
    assert mismatches == []

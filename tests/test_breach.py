"""Breach scenario: commentary must flag breaches and still verify PASSED.

The shipped seed data is clean (0 breaches), so this test hand-builds an
over-limit metrics bundle and drives the real drafter + verification nodes.
"""
from pathlib import Path

from src.graph import commentary_drafter, control_verification_node
from src.policy_retriever import retrieve_policies
from src.verify import verify_commentary

POLICY_DIR = Path(__file__).resolve().parent.parent / "data" / "policies"


def _breach_metrics():
    return {
        "quarter": "Q4",
        "total_exposure_usd": 1000.00,
        "loan_count": 10,
        "queries_run": ["summary"],
        "sql_queries": ["SELECT 1"],
        "sector_concentration": {
            "quarter": "Q4",
            "total_exposure_usd": 1000.00,
            "loan_count": 10,
            "by_sector": [
                {"sector": "Energy", "n_loans": 4, "exposure_usd": 450.00, "pct": 45.00},
                {"sector": "Technology", "n_loans": 6, "exposure_usd": 550.00, "pct": 55.00},
            ],
            "top_sector": {"sector": "Technology", "n_loans": 6,
                           "exposure_usd": 550.00, "pct": 55.00},
            "sql": [],
        },
        "delinquency": {
            "quarter": "Q4", "compare_quarter": "Q3",
            "delinquent_exposure_usd": 100.00, "total_exposure_usd": 1000.00,
            "delinquency_rate_30plus_pct": 10.00, "delinquent_loan_count": 2,
            "loan_count": 10, "prev_quarter_rate_pct": 2.00,
            "spike_qoq_pp": 8.00, "sql": [],
        },
        "utilization": {
            "quarter": "Q4", "avg_utilization_pct": 95.00,
            "max_utilization_pct": 110.00, "n_loans_above_85pct": 8,
            "loan_count": 10, "pct_loans_above_85pct": 80.00, "sql": [],
        },
    }


def test_breach_metrics_flagged_and_verified():
    pol = retrieve_policies("sector concentration delinquency utilization limits", POLICY_DIR)
    metrics = _breach_metrics()
    out = commentary_drafter({"metrics": metrics, "policy_thresholds": pol["thresholds"],
                              "policy_version_cited": pol["version_cited"]})
    assert out["draft"]["refusal"] is False
    flagged = {b["metric"] for b in out["draft"]["policy_breaches"]}
    assert flagged == {"sector_concentration", "delinquency_spike_qoq",
                       "exposure_to_limit_utilization"}, flagged
    passed, mismatches = verify_commentary(out["draft_text"], metrics, pol["thresholds"])
    assert passed is True, mismatches


def test_breach_draft_fails_after_max_retries_when_tampered():
    pol = retrieve_policies("sector concentration delinquency", POLICY_DIR)
    metrics = _breach_metrics()
    out = commentary_drafter({"metrics": metrics, "policy_thresholds": pol["thresholds"],
                              "policy_version_cited": pol["version_cited"]})
    tampered = out["draft_text"].replace("$1,000.00", "$7,777,777.00")
    res = control_verification_node({"metrics": metrics, "policy_thresholds": pol["thresholds"],
                                      "draft_text": tampered, "retries": 2})
    assert res["verification_status"] == "FAILED"
    assert res["verification_mismatches"]

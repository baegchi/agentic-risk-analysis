"""Control & Verification Node: must catch a deliberately injected wrong number."""
from pathlib import Path

from src.graph import _mock_draft, control_verification_node
from src.policy_retriever import retrieve_policies
from src.tools_sql import run_planned_queries
from src.verify import verify_commentary

DB = Path(__file__).resolve().parent.parent / "data" / "portfolio.duckdb"
POLICY_DIR = Path(__file__).resolve().parent.parent / "data" / "policies"


def _good_state():
    metrics = run_planned_queries(["summary"], "Q4", DB)
    pol = retrieve_policies("Q4 sector concentrations delinquency", POLICY_DIR)
    mock = _mock_draft(metrics, pol["thresholds"], pol["version_cited"])
    return {
        "metrics": metrics, "policy_thresholds": pol["thresholds"],
        "draft": mock["draft"], "draft_text": mock["draft_text"], "retries": 0,
    }


def test_correct_draft_passes():
    st = _good_state()
    passed, mismatches = verify_commentary(
        st["draft_text"], st["metrics"], st["policy_thresholds"]
    )
    assert passed is True, mismatches
    out = control_verification_node(st)
    assert out["verification_status"] == "PASSED"


def test_injected_wrong_number_is_caught():
    st = _good_state()
    total = st["metrics"]["total_exposure_usd"]
    correct = f"${total:,.2f}"
    assert correct in st["draft_text"]
    tampered = st["draft_text"].replace(correct, "$99,999,999.00")
    passed, mismatches = verify_commentary(tampered, st["metrics"], st["policy_thresholds"])
    assert passed is False
    assert any("total_exposure" in m or "hallucinated" in m for m in mismatches)


def test_verification_retries_then_fails():
    st = _good_state()
    total = st["metrics"]["total_exposure_usd"]
    st["draft_text"] = st["draft_text"].replace(f"${total:,.2f}", "$99,999,999.00")
    out1 = control_verification_node({**st, "retries": 0})
    assert out1["verification_status"] == "PENDING"  # routed back to drafter
    assert out1["retries"] == 1
    out2 = control_verification_node({**st, "retries": 2})
    assert out2["verification_status"] == "FAILED"  # max retries exhausted

"""Policy version prioritization: latest version must always win."""
from pathlib import Path

from src.policy_retriever import latest_per_family, load_policies, retrieve_policies

POLICY_DIR = Path(__file__).resolve().parent.parent / "data" / "policies"


def test_latest_version_cited():
    res = retrieve_policies("Summarize Q4 sector risk concentrations and delinquency spikes", POLICY_DIR)
    assert "v2" in res["version_cited"], f"outdated policy cited: {res['version_cited']}"
    assert "v1" not in res["version_cited"].replace("provisioning_policy_v1", "")


def test_authoritative_thresholds_come_from_v2():
    res = retrieve_policies("risk appetite thresholds concentration delinquency limit", POLICY_DIR)
    assert res["thresholds"]["max_sector_concentration_pct"] == 20.00
    assert res["thresholds"]["delinquency_spike_limit_pct"] == 3.00
    assert res["thresholds"]["exposure_to_limit_cap_pct"] == 85.00


def test_outdated_v1_never_authoritative():
    docs = load_policies(POLICY_DIR)
    latest = latest_per_family(docs)
    assert latest["credit_risk_policy"]["file"] == "credit_risk_policy_v2.md"
    assert latest["credit_risk_policy"]["version"] == 2

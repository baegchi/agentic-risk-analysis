"""Multi-node LangGraph workflow: planner -> SQL -> policy RAG -> drafter -> verification."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from langgraph.graph import END, StateGraph

from .audit import log_run
from .llm import generate_structured_json, llm_config
from .policy_retriever import retrieve_policies
from .schemas import RiskCommentary, RiskState
from .tools_sql import ALLOWED_QUERY_NAMES, run_planned_queries, validate_quarter
from .verify import verify_commentary

MAX_RETRIES = 2
DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "portfolio.duckdb"
DEFAULT_POLICY_DIR = Path(__file__).resolve().parent.parent / "data" / "policies"

_QUARTER_RE = re.compile(r"Q([1-4])", re.IGNORECASE)


def _fmt_money(v: float) -> str:
    return f"${float(v):,.2f}"


def _fmt_pct(v: float) -> str:
    return f"{float(v):.2f}%"


# ---------------------------------------------------------------- Node 1
def query_planner(state: RiskState) -> dict[str, Any]:
    question = (state.get("question") or "").strip()
    m = _QUARTER_RE.search(question.upper())
    quarter = f"Q{m.group(1)}" if m else (state.get("quarter") or "Q4")
    quarter = validate_quarter(quarter)
    q = question.lower()
    planned: list[str] = []
    if any(k in q for k in ("sector", "concentration", "exposure by", "top sector")):
        planned.append("sector_concentration")
    if any(k in q for k in ("delinquen", "past due", "dpd", "spike", "default")):
        planned.append("delinquency")
    if any(k in q for k in ("utili", "limit", "cap", "exposure-to-limit", "exposure to limit")):
        planned.append("utilization")
    if not planned or any(k in q for k in ("summar", "overall", "all", "risk", "quarter")):
        planned = ["summary"]  # summary runs all three analytics
    # de-dupe, keep order
    seen, ordered = set(), []
    for p in planned:
        if p not in seen and p in ALLOWED_QUERY_NAMES:
            seen.add(p)
            ordered.append(p)
    return {"question": question, "quarter": quarter, "planned_queries": ordered}


# ---------------------------------------------------------------- Node 2
def sql_analytics_tool(state: RiskState) -> dict[str, Any]:
    db_path = state.get("trace", {}).get("db_path") or os.getenv("DB_PATH") or str(DEFAULT_DB)
    metrics = run_planned_queries(
        state.get("planned_queries") or ["summary"],
        state.get("quarter") or "Q4",
        db_path,
    )
    return {
        "metrics": metrics,
        "sql_queries": metrics.get("sql_queries", []),
        "trace": {**(state.get("trace") or {}), "db_path": str(db_path)},
    }


# ---------------------------------------------------------------- Node 3
def policy_rag_retriever(state: RiskState) -> dict[str, Any]:
    policy_dir = state.get("trace", {}).get("policy_dir") or os.getenv("POLICY_DIR") or str(
        DEFAULT_POLICY_DIR
    )
    res = retrieve_policies(state.get("question", ""), policy_dir)
    return {
        "policy_context": res["context"],
        "policy_version_cited": res["version_cited"],
        "policy_thresholds": res["thresholds"],
        "trace": {**(state.get("trace") or {}), "policy_dir": str(policy_dir),
                  "policy_ranked": res.get("ranked", [])},
    }


# ---------------------------------------------------------------- Node 4 helpers
def _refusal(reason: str) -> dict[str, Any]:
    text = f"REFUSAL — insufficient evidence. {reason} No numeric claims are made."
    draft = {
        "executive_summary": text, "sector_concentration_analysis": "",
        "delinquency_analysis": "", "limit_utilization_analysis": "",
        "policy_breaches": [], "recommendations": ["Collect complete evidence before publishing commentary."],
        "numbers_cited": [], "policy_version": "none",
        "refusal": True, "refusal_reason": reason,
    }
    return {"draft": draft, "draft_text": text}


def _mock_draft(metrics: dict[str, Any], thresholds: dict[str, float], version: str) -> dict[str, Any]:
    sc = metrics.get("sector_concentration", {})
    dq = metrics.get("delinquency", {})
    ut = metrics.get("utilization", {})
    top = sc.get("top_sector", {})
    total = metrics.get("total_exposure_usd", sc.get("total_exposure_usd", 0.0))
    max_conc = float(thresholds.get("max_sector_concentration_pct", 20.0))
    spike_lim = float(thresholds.get("delinquency_spike_limit_pct", 3.0))
    cap = float(thresholds.get("exposure_to_limit_cap_pct", 85.0))

    breaches = []
    top_pct = float(top.get("pct", 0.0))
    spike = float(dq.get("spike_qoq_pp", 0.0))
    avg_util = float(ut.get("avg_utilization_pct", 0.0))
    if top_pct > max_conc:
        breaches.append({"metric": "sector_concentration",
                         "observed_value": _fmt_pct(top_pct), "threshold": _fmt_pct(max_conc),
                         "policy_reference": version})
    if dq.get("compare_quarter") and spike > spike_lim:
        breaches.append({"metric": "delinquency_spike_qoq",
                         "observed_value": f"{spike:.2f}pp", "threshold": f"{spike_lim:.2f}pp",
                         "policy_reference": version})
    if avg_util > cap:
        breaches.append({"metric": "exposure_to_limit_utilization",
                         "observed_value": _fmt_pct(avg_util), "threshold": _fmt_pct(cap),
                         "policy_reference": version})

    recs = []
    if any(b["metric"] == "sector_concentration" for b in breaches):
        recs.append(f"Reduce {top.get('sector', 'top-sector')} concentration below {_fmt_pct(max_conc)} via limit cuts or syndications.")
    else:
        recs.append("Maintain current sector limits; no concentration breach observed.")
    if any(b["metric"] == "delinquency_spike_qoq" for b in breaches):
        recs.append("Intensify collections on 30+ DPD bucket and review provisioning.")
    else:
        recs.append("Continue standard delinquency monitoring.")
    recs.append("Enforce exposure-to-limit discipline on facilities above 85% utilization.")

    numbers = [_fmt_money(total), _fmt_money(top.get("exposure_usd", 0.0)), _fmt_pct(top_pct),
               _fmt_money(dq.get("delinquent_exposure_usd", 0.0)),
               _fmt_pct(float(dq.get("delinquency_rate_30plus_pct", 0.0))),
               _fmt_pct(avg_util), _fmt_pct(max_conc), _fmt_pct(spike_lim), _fmt_pct(cap)]

    exec_sum = (
        f"For {metrics.get('quarter', 'Q4')}, total portfolio exposure is {_fmt_money(total)} "
        f"across {metrics.get('loan_count', sc.get('loan_count', 0)):,} loans. "
        f"Top sector is {top.get('sector', 'n/a')} at {_fmt_money(top.get('exposure_usd', 0.0))} "
        f"({_fmt_pct(top_pct)} of exposure) against a policy cap of {_fmt_pct(max_conc)}. "
        f"30+ DPD delinquency stands at {_fmt_pct(float(dq.get('delinquency_rate_30plus_pct', 0.0)))} "
        f"({_fmt_money(dq.get('delinquent_exposure_usd', 0.0))}) with a QoQ move of {spike:.2f}pp "
        f"(limit {spike_lim:.2f}pp). Average exposure-to-limit utilization is {_fmt_pct(avg_util)} "
        f"(cap {_fmt_pct(cap)}). Breaches flagged: {len(breaches)}."
    )
    draft = {
        "executive_summary": exec_sum,
        "sector_concentration_analysis": (
            f"{top.get('sector', 'n/a')} concentration is {_fmt_pct(top_pct)} "
            f"({_fmt_money(top.get('exposure_usd', 0.0))} of {_fmt_money(total)}), "
            f"policy maximum {_fmt_pct(max_conc)}. "
            + ("BREACH: concentration exceeds appetite." if top_pct > max_conc
               else "Within appetite.")
        ),
        "delinquency_analysis": (
            f"30+ DPD rate {_fmt_pct(float(dq.get('delinquency_rate_30plus_pct', 0.0)))} "
            f"({_fmt_money(dq.get('delinquent_exposure_usd', 0.0))}); prior quarter "
            f"{dq.get('compare_quarter', 'n/a')} at "
            f"{_fmt_pct(float(dq.get('prev_quarter_rate_pct') or 0.0))}, "
            f"a change of {spike:.2f}pp vs limit {spike_lim:.2f}pp. "
            + ("BREACH: spike exceeds limit." if dq.get("compare_quarter") and spike > spike_lim
               else "Spike within limit.")
        ),
        "limit_utilization_analysis": (
            f"Average utilization {_fmt_pct(avg_util)} (max {_fmt_pct(float(ut.get('max_utilization_pct', 0.0)))}, "
            f"{ut.get('n_loans_above_85pct', 0):,} loans above 85%); cap {_fmt_pct(cap)}. "
            + ("BREACH: average utilization above cap." if avg_util > cap else "Within cap.")
        ),
        "policy_breaches": breaches,
        "recommendations": recs,
        "numbers_cited": numbers,
        "policy_version": version,
        "refusal": False,
        "refusal_reason": None,
    }
    # Validate shape with Pydantic (raises if broken) then render text.
    RiskCommentary(**draft)
    return {"draft": draft, "draft_text": _render(draft)}


def _render(d: dict[str, Any]) -> str:
    lines = [
        "EXECUTIVE SUMMARY", d["executive_summary"], "",
        "SECTOR CONCENTRATION", d["sector_concentration_analysis"], "",
        "DELINQUENCY", d["delinquency_analysis"], "",
        "LIMIT UTILIZATION", d["limit_utilization_analysis"], "",
        "POLICY BREACHES",
    ]
    if d["policy_breaches"]:
        for b in d["policy_breaches"]:
            lines.append(f"- {b['metric']}: observed {b['observed_value']} vs {b['threshold']} [{b['policy_reference']}]")
    else:
        lines.append("- None. All metrics within appetite.")
    lines += ["", "RECOMMENDATIONS"]
    lines += [f"- {r}" for r in d["recommendations"]]
    lines += ["", f"Policy: {d['policy_version']}"]
    return "\n".join(lines)


# ---------------------------------------------------------------- Node 4
def commentary_drafter(state: RiskState) -> dict[str, Any]:
    metrics = state.get("metrics") or {}
    thresholds = state.get("policy_thresholds") or {}
    version = state.get("policy_version_cited") or "none"
    sc = metrics.get("sector_concentration") or {}
    # Guardrail: refuse when evidence is missing.
    if not metrics or (not sc and not metrics.get("delinquency") and not metrics.get("utilization")):
        return _refusal("SQL analytics returned no metrics for the requested quarter.")
    if (metrics.get("loan_count", sc.get("loan_count", 1)) or 0) == 0:
        return _refusal("Zero loans found for the requested quarter; cannot compute concentrations.")
    if not thresholds or version == "none":
        return _refusal("No authoritative policy thresholds retrieved; refusing to draft.")

    # Live LLM attempt (exact-number prompt + JSON schema + 1 repair retry).
    # Any failure -> deterministic mock. draft_source records what REALLY wrote it.
    schema = RiskCommentary.model_json_schema()
    base_prompt = (
        "Draft a RiskCommentary JSON object with EXACT numbers from:\nMETRICS:\n"
        + json.dumps(metrics, indent=1)[:6000]
        + "\nTHRESHOLDS:\n" + json.dumps(thresholds)
        + f"\nPOLICY VERSION: {version}\n"
        + "JSON SCHEMA (types are mandatory - policy_breaches, recommendations and "
        + "numbers_cited MUST be arrays, refusal MUST be boolean):\n"
        + json.dumps(schema)[:4000]
        + "\nCopy every dollar/percent value character-for-character. "
        + "Write every percentage with a % sign (e.g. 14.87%) and every "
        + "quarter-over-quarter move with a pp suffix (e.g. -0.12pp). "
        + "If evidence were missing, return "
        + '{"refusal": true, "refusal_reason": "...", "policy_version": "none", '
        + '"executive_summary": "", "sector_concentration_analysis": "", '
        + '"delinquency_analysis": "", "limit_utilization_analysis": "", '
        + '"policy_breaches": [], "recommendations": [], "numbers_cited": []}.'
    )
    live = generate_structured_json(base_prompt)
    if live is not None:
        try:
            d = RiskCommentary(**live).model_dump()
        except Exception as first_err:  # noqa: BLE001 - one repair retry, then mock fallback
            live = generate_structured_json(
                base_prompt + "\nYour previous reply failed validation with this error:\n"
                + str(first_err)[:800]
                + "\nFix ONLY the schema violations, keep all numbers identical, "
                + "return ONLY the corrected JSON."
            )
            d = None
            if live is not None:
                try:
                    d = RiskCommentary(**live).model_dump()
                except Exception:  # noqa: BLE001 - repair failed, fall through to mock
                    d = None  # fall through to mock
        else:
            pass
        if d is not None and not d.get("refusal"):
            return {"draft": d, "draft_text": _render(d), "draft_source": "live"}
    mock = _mock_draft(metrics, thresholds, version)
    mock["draft_source"] = "mock"
    return {**mock, "draft_source": "mock"}


# ---------------------------------------------------------------- Node 5
def control_verification_node(state: RiskState) -> dict[str, Any]:
    retries = int(state.get("retries") or 0)
    draft_text = state.get("draft_text") or ""
    passed, mismatches = verify_commentary(
        draft_text, state.get("metrics"), state.get("policy_thresholds")
    )
    if passed:
        return {"verification_status": "PASSED", "verification_mismatches": [],
                "retries": retries}
    if retries < MAX_RETRIES:
        # send back to drafter; keep FAILED details for the audit trail
        return {"verification_status": "PENDING",
                "verification_mismatches": mismatches, "retries": retries + 1}
    return {"verification_status": "FAILED", "verification_mismatches": mismatches,
            "retries": retries}


def _route_after_verification(state: RiskState) -> str:
    status = state.get("verification_status")
    if status == "PASSED":
        return "end"
    if status == "FAILED":
        return "end"
    return "retry"  # PENDING -> back to commentary_drafter


def build_graph():
    g = StateGraph(RiskState)
    g.add_node("query_planner", query_planner)
    g.add_node("sql_analytics_tool", sql_analytics_tool)
    g.add_node("policy_rag_retriever", policy_rag_retriever)
    g.add_node("commentary_drafter", commentary_drafter)
    g.add_node("control_verification_node", control_verification_node)
    g.set_entry_point("query_planner")
    g.add_edge("query_planner", "sql_analytics_tool")
    g.add_edge("sql_analytics_tool", "policy_rag_retriever")
    g.add_edge("policy_rag_retriever", "commentary_drafter")
    g.add_edge("commentary_drafter", "control_verification_node")
    g.add_conditional_edges(
        "control_verification_node", _route_after_verification,
        {"retry": "commentary_drafter", "end": END},
    )
    return g.compile()


def run_analysis(
    question: str,
    quarter: str | None = None,
    db_path: str | Path | None = None,
    policy_dir: str | Path | None = None,
    audit_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run the full graph and append a JSONL audit trace. Returns final state."""
    cfg = llm_config()
    initial: RiskState = {
        "question": question, "quarter": quarter or "",
        "verification_status": "PENDING", "verification_mismatches": [],
        "retries": 0,
        "trace": {"db_path": str(db_path or os.getenv("DB_PATH") or str(DEFAULT_DB)),
                  "policy_dir": str(policy_dir or os.getenv("POLICY_DIR") or str(DEFAULT_POLICY_DIR))},
    }
    app = build_graph()
    final = app.invoke(initial)
    log_run({
        "question": final.get("question", question),
        "quarter": final.get("quarter", ""),
        "sql_queries": final.get("sql_queries", []),
        "raw_tool_outputs": final.get("metrics", {}),
        "policy_version_cited": final.get("policy_version_cited", ""),
        "verification_status": final.get("verification_status", "PENDING"),
        "verification_mismatches": final.get("verification_mismatches", []),
        "retries": final.get("retries", 0),
        "draft_text": final.get("draft_text", ""),
        "llm_mode": f"{cfg['provider']}/{cfg['model']}",
        "draft_source": final.get("draft_source", "mock"),
    }, path=audit_path)
    return final

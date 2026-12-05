"""Deterministic Control & Verification Node.

Parses every numeric claim in the drafted commentary and cross-checks it
against raw SQL tool outputs. No LLM involved.
"""
from __future__ import annotations

import re
import typing as _t

Any = _t.Any
Dict = dict
List = list
Tuple = tuple

_MONEY_RE = re.compile(r"\$\s?(\d[\d,]*\.?\d*)")
_PCT_RE = re.compile(r"(-?\d[\d,]*\.?\d*)\s*(?:%|pp\b|percentage points?\b)")
_NUM_RE = re.compile(r"\d[\d,]*\.?\d*")


def _to_float(s: str) -> float:
    return float(s.replace(",", "").strip())


def _extract_money(text: str) -> List[float]:
    return [_to_float(m) for m in _MONEY_RE.findall(text or "")]


def _extract_pcts(text: str) -> List[float]:
    return [_to_float(m) for m in _PCT_RE.findall(text or "")]


def _close_any(values: List[float], expected: float, tol: float) -> bool:
    return any(abs(v - expected) <= tol for v in values)


def _fmt_money(v: float) -> str:
    return f"${v:,.2f}"


def verify_commentary(
    draft_text: str,
    metrics: Dict[str, Any] | None,
    thresholds: Dict[str, float] | None,
) -> Tuple[bool, List[str]]:
    """Return (passed, mismatches). Pure/deterministic — safe to unit test."""
    mismatches: List[str] = []
    if not draft_text or not draft_text.strip():
        return False, ["draft is empty: no verifiable numeric claims present"]
    # Refusal drafts are valid WITHOUT numeric claims (checked before metrics,
    # since a refusal by definition carries no evidence to verify).
    if "REFUSAL" in draft_text.upper() and "insufficient evidence" in draft_text.lower():
        return True, []
    if not metrics:
        return False, ["no metrics available to verify against (evidence missing)"]

    money_vals = _extract_money(draft_text)
    pct_vals = _extract_pcts(draft_text)
    thresholds = thresholds or {}

    # --- expected key metrics -------------------------------------------------
    sc = (metrics.get("sector_concentration") or {})
    dq = (metrics.get("delinquency") or {})
    ut = (metrics.get("utilization") or {})

    expected_money: List[Tuple[str, float]] = []
    if metrics.get("total_exposure_usd") is not None:
        expected_money.append(("total_exposure_usd", float(metrics["total_exposure_usd"])))
    if sc.get("total_exposure_usd") is not None:
        expected_money.append(("quarter_total_exposure_usd", float(sc["total_exposure_usd"])))
    if sc.get("top_sector", {}).get("exposure_usd") is not None:
        expected_money.append(("top_sector_exposure_usd", float(sc["top_sector"]["exposure_usd"])))
    if dq.get("delinquent_exposure_usd") is not None:
        expected_money.append(("delinquent_exposure_usd", float(dq["delinquent_exposure_usd"])))

    expected_pcts: List[Tuple[str, float]] = []
    if sc.get("top_sector", {}).get("pct") is not None:
        expected_pcts.append(("top_sector_concentration_pct", float(sc["top_sector"]["pct"])))
    if dq.get("delinquency_rate_30plus_pct") is not None:
        expected_pcts.append(("delinquency_rate_30plus_pct", float(dq["delinquency_rate_30plus_pct"])))
    if dq.get("spike_qoq_pp") is not None and dq.get("compare_quarter"):
        expected_pcts.append(("delinquency_spike_qoq_pp", float(dq["spike_qoq_pp"])))
    if ut.get("avg_utilization_pct") is not None:
        expected_pcts.append(("avg_utilization_pct", float(ut["avg_utilization_pct"])))

    for name, exp in expected_money:
        if not _close_any(money_vals, exp, tol=1.0):
            mismatches.append(
                f"{name}: expected {_fmt_money(exp)} not found in commentary "
                f"(found money values: {[_fmt_money(v) for v in money_vals][:8]})"
            )
    for name, exp in expected_pcts:
        if not _close_any(pct_vals, exp, tol=0.02):
            mismatches.append(
                f"{name}: expected {exp:.2f}% not found in commentary "
                f"(found pct values: {[f'{v:.2f}%' for v in pct_vals][:10]})"
            )

    # --- policy thresholds cited must match authoritative values ---------------
    for key, exp in thresholds.items():
        if exp is None:
            continue
        if not _close_any(pct_vals, float(exp), tol=0.02):
            mismatches.append(
                f"policy threshold {key}: expected {float(exp):.2f}% not cited in commentary"
            )

    # --- hallucinated-money detection -----------------------------------------
    # Any large $ amount in the draft that matches NO known metric is flagged.
    known_money = [v for _, v in expected_money]
    for claimed in money_vals:
        if claimed < 1000:
            continue
        if not _close_any(known_money + _all_sector_exposures(sc), claimed, tol=1.0):
            mismatches.append(
                f"hallucinated amount: {_fmt_money(claimed)} appears in commentary "
                f"but matches no SQL tool output"
            )
            break  # one flag is enough to fail the run

    return (len(mismatches) == 0), mismatches


def _all_sector_exposures(sc: Dict[str, Any]) -> List[float]:
    out = []
    for row in sc.get("by_sector", []) or []:
        try:
            out.append(float(row.get("exposure_usd", 0.0)))
        except (TypeError, ValueError):
            continue
    return out

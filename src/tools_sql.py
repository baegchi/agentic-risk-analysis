"""Deterministic, read-only SQL analytics tool over DuckDB.

Security: no raw SQL from the LLM is ever executed. The planner may only pick
from an allowlist of query templates; quarter values are validated against a
strict regex and bound as parameters.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import duckdb

ALLOWED_QUARTERS = {"Q1", "Q2", "Q3", "Q4"}
ALLOWED_QUERY_NAMES = {"sector_concentration", "delinquency", "utilization", "summary"}
_QUARTER_RE = re.compile(r"^Q[1-4]$")

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "portfolio.duckdb"


def validate_quarter(q: str) -> str:
    q = (q or "").strip().upper()
    if not _QUARTER_RE.match(q) or q not in ALLOWED_QUARTERS:
        raise ValueError(f"Invalid quarter: {q!r}. Must be one of {sorted(ALLOWED_QUARTERS)}")
    return q


def _connect(db_path: str | Path | None):
    path = str(db_path or DEFAULT_DB)
    # Read-only guard: open read_only when the file exists; fall back otherwise
    # (DuckDB requires the file to exist for read_only=True).
    if Path(path).exists():
        return duckdb.connect(path, read_only=True)
    return duckdb.connect(path)


def get_sector_concentration(quarter: str, db_path: str | Path | None = None) -> dict[str, Any]:
    quarter = validate_quarter(quarter)
    sql = (
        "SELECT sector, COUNT(*) AS n_loans, SUM(exposure_usd) AS exposure "
        "FROM loans WHERE quarter = ? GROUP BY sector ORDER BY exposure DESC"
    )
    total_sql = "SELECT SUM(exposure_usd) AS total, COUNT(*) AS n FROM loans WHERE quarter = ?"
    con = _connect(db_path)
    try:
        rows = con.execute(sql, [quarter]).fetchall()
        total_row = con.execute(total_sql, [quarter]).fetchone()
    finally:
        con.close()
    total = float(total_row[0] or 0.0)
    sectors = [
        {"sector": r[0], "n_loans": int(r[1]), "exposure_usd": float(r[2]),
         "pct": round(float(r[2]) / total * 100, 2) if total else 0.0}
        for r in rows
    ]
    top = sectors[0] if sectors else {"sector": "n/a", "exposure_usd": 0.0, "pct": 0.0}
    return {
        "quarter": quarter,
        "total_exposure_usd": round(total, 2),
        "loan_count": int(total_row[1] or 0),
        "by_sector": sectors,
        "top_sector": top,
        "sql": [sql, total_sql],
    }


def get_delinquency(
    quarter: str,
    compare_quarter: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    quarter = validate_quarter(quarter)
    sql = (
        "SELECT "
        "SUM(CASE WHEN days_past_due > 30 THEN exposure_usd ELSE 0 END) AS dq_exp, "
        "SUM(exposure_usd) AS total_exp, "
        "SUM(CASE WHEN days_past_due > 30 THEN 1 ELSE 0 END) AS dq_n, "
        "COUNT(*) AS n "
        "FROM loans WHERE quarter = ?"
    )
    con = _connect(db_path)
    try:
        row = con.execute(sql, [quarter]).fetchone()

        def rate(q: str) -> float:
            r = con.execute(sql, [q]).fetchone()
            tot = float(r[1] or 0.0)
            return round(float(r[0] or 0.0) / tot * 100, 2) if tot else 0.0

        current_rate = rate(quarter)
        prev_rate = rate(compare_quarter) if compare_quarter else None
    finally:
        con.close()
    total = float(row[1] or 0.0)
    return {
        "quarter": quarter,
        "compare_quarter": compare_quarter,
        "delinquent_exposure_usd": round(float(row[0] or 0.0), 2),
        "total_exposure_usd": round(total, 2),
        "delinquency_rate_30plus_pct": current_rate,
        "delinquent_loan_count": int(row[2] or 0),
        "loan_count": int(row[3] or 0),
        "prev_quarter_rate_pct": prev_rate,
        "spike_qoq_pp": round(current_rate - prev_rate, 2) if prev_rate is not None else 0.0,
        "sql": [sql],
    }


def get_utilization(quarter: str, db_path: str | Path | None = None) -> dict[str, Any]:
    quarter = validate_quarter(quarter)
    sql = (
        "SELECT AVG(exposure_usd / NULLIF(credit_limit_usd, 0)) * 100 AS avg_util, "
        "MAX(exposure_usd / NULLIF(credit_limit_usd, 0)) * 100 AS max_util, "
        "SUM(CASE WHEN exposure_usd / NULLIF(credit_limit_usd, 0) > 0.85 THEN 1 ELSE 0 END) AS n_above85, "
        "COUNT(*) AS n FROM loans WHERE quarter = ?"
    )
    con = _connect(db_path)
    try:
        row = con.execute(sql, [quarter]).fetchone()
    finally:
        con.close()
    n = int(row[3] or 0)
    return {
        "quarter": quarter,
        "avg_utilization_pct": round(float(row[0] or 0.0), 2),
        "max_utilization_pct": round(float(row[1] or 0.0), 2),
        "n_loans_above_85pct": int(row[2] or 0),
        "loan_count": n,
        "pct_loans_above_85pct": round(int(row[2] or 0) / n * 100, 2) if n else 0.0,
        "sql": [sql],
    }


def run_planned_queries(
    planned: list[str], quarter: str, db_path: str | Path | None = None
) -> dict[str, Any]:
    """Execute only allowlisted query names. Unknown names raise ValueError (never SQL)."""
    quarter = validate_quarter(quarter)
    for name in planned:
        if name not in ALLOWED_QUERY_NAMES:
            raise ValueError(f"Blocked non-allowlisted query: {name!r}")
    out: dict[str, Any] = {"quarter": quarter, "queries_run": list(planned), "sql_queries": []}
    if "summary" in planned or "sector_concentration" in planned:
        sc = get_sector_concentration(quarter, db_path)
        out["sector_concentration"] = sc
        out["sql_queries"].extend(sc["sql"])
        out["total_exposure_usd"] = sc["total_exposure_usd"]
        out["loan_count"] = sc["loan_count"]
    if "summary" in planned or "delinquency" in planned:
        prev = {"Q4": "Q3", "Q3": "Q2", "Q2": "Q1"}.get(quarter)
        dq = get_delinquency(quarter, prev, db_path)
        out["delinquency"] = dq
        out["sql_queries"].extend(dq["sql"])
    if "summary" in planned or "utilization" in planned:
        ut = get_utilization(quarter, db_path)
        out["utilization"] = ut
        out["sql_queries"].extend(ut["sql"])
    return out

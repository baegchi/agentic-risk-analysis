"""SQL tool accuracy: tool outputs must match independent DuckDB queries."""
from pathlib import Path

import duckdb

from src.tools_sql import (
    get_delinquency,
    get_sector_concentration,
    get_utilization,
    run_planned_queries,
)

DB = Path(__file__).resolve().parent.parent / "data" / "portfolio.duckdb"


def _con():
    return duckdb.connect(str(DB), read_only=True)


def test_total_exposure_matches_direct_sql():
    got = get_sector_concentration("Q4", DB)
    con = _con()
    try:
        exp = con.execute("SELECT SUM(exposure_usd) FROM loans WHERE quarter='Q4'").fetchone()[0]
        n = con.execute("SELECT COUNT(*) FROM loans WHERE quarter='Q4'").fetchone()[0]
    finally:
        con.close()
    assert got["total_exposure_usd"] == round(float(exp), 2)
    assert got["loan_count"] == n
    assert n > 0


def test_sector_pcts_sum_to_100():
    got = get_sector_concentration("Q4", DB)
    assert abs(sum(s["pct"] for s in got["by_sector"]) - 100.0) < 0.5
    top = got["top_sector"]
    assert top["pct"] == max(s["pct"] for s in got["by_sector"])


def test_delinquency_rate_matches_direct_sql():
    got = get_delinquency("Q4", "Q3", DB)
    con = _con()
    try:
        row = con.execute(
            "SELECT SUM(CASE WHEN days_past_due > 30 THEN exposure_usd ELSE 0 END), "
            "SUM(exposure_usd) FROM loans WHERE quarter='Q4'"
        ).fetchone()
    finally:
        con.close()
    expected = round(float(row[0] or 0) / float(row[1]) * 100, 2)
    assert got["delinquency_rate_30plus_pct"] == expected
    assert got["spike_qoq_pp"] == round(
        got["delinquency_rate_30plus_pct"] - (got["prev_quarter_rate_pct"] or 0), 2
    )


def test_utilization_matches_direct_sql():
    got = get_utilization("Q4", DB)
    con = _con()
    try:
        row = con.execute(
            "SELECT AVG(exposure_usd/NULLIF(credit_limit_usd,0))*100 FROM loans WHERE quarter='Q4'"
        ).fetchone()
    finally:
        con.close()
    assert got["avg_utilization_pct"] == round(float(row[0] or 0), 2)


def test_allowlist_blocks_unknown_queries():
    import pytest

    with pytest.raises(ValueError, match="Blocked non-allowlisted"):
        run_planned_queries(["DROP TABLE loans"], "Q4", DB)

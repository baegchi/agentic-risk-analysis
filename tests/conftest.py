"""Session fixture: ensure the 50k-row DuckDB exists before any test runs."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LLM_MODE", "mock")
os.environ.setdefault("LLM_PROVIDER", "mock")

DB = ROOT / "data" / "portfolio.duckdb"


@pytest.fixture(scope="session", autouse=True)
def _ensure_db():
    if not DB.exists() or DB.stat().st_size == 0:
        import duckdb

        from scripts.generate_data import gen_rows

        DB.parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(str(DB))
        try:
            con.execute(
                """CREATE TABLE IF NOT EXISTS loans (
                    loan_id VARCHAR PRIMARY KEY, sector VARCHAR, region VARCHAR,
                    exposure_usd DOUBLE, credit_limit_usd DOUBLE, pd_score DOUBLE,
                    lgd DOUBLE, days_past_due INTEGER, quarter VARCHAR)"""
            )
            if con.execute("SELECT COUNT(*) FROM loans").fetchone()[0] < 50000:
                con.execute("DELETE FROM loans")
                con.executemany(
                    "INSERT INTO loans VALUES (?,?,?,?,?,?,?,?,?)",
                    list(gen_rows(50000, 42)),
                )
        finally:
            con.close()
    yield

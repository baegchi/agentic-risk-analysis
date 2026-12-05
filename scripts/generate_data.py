"""Synthetic portfolio generator: 50,000 loan records -> data/portfolio.duckdb.

Run:  python scripts/generate_data.py [--n 50000] [--db data/portfolio.duckdb] [--seed 42]
"""
from __future__ import annotations

import argparse
import random
from pathlib import Path

import duckdb

SECTORS = [
    "Technology", "Healthcare", "Energy", "Financial Services", "Industrials",
    "Real Estate", "Consumer & Retail", "Construction", "Utilities", "Materials",
]
REGIONS = ["North America", "Europe", "APAC", "LATAM", "MEA"]
QUARTERS = ["Q1", "Q2", "Q3", "Q4"]
# Quarter weights: full-year book with Q4 slightly overweight.
Q_W = [0.22, 0.23, 0.25, 0.30]


def gen_rows(n: int, seed: int):
    rng = random.Random(seed)
    for i in range(1, n + 1):
        sector = rng.choices(
            SECTORS,
            weights=[16, 12, 10, 14, 11, 13, 9, 6, 5, 4],  # Real Estate/Tech concentrated
        )[0]
        region = rng.choices(REGIONS, weights=[40, 25, 20, 10, 5])[0]
        # Exposure: lognormal-ish between ~10k and ~5M
        exposure = round(min(5_000_000, max(10_000, rng.lognormvariate(11.5, 1.0))), 2)
        # Limit: exposure * (1 + buffer); ~8% of loans breach 100% (over-limit)
        buffer = rng.choices([rng.uniform(0.05, 0.5), rng.uniform(-0.08, 0.0)],
                             weights=[92, 8])[0]
        limit = round(exposure * (1 + buffer), 2)
        pd_score = round(min(0.35, max(0.0005, rng.lognormvariate(-4.5, 1.1))), 5)
        lgd = round(rng.uniform(0.10, 0.80), 4)
        # DPD: 70% current, 15% 1-30, 10% 31-90, 5% 90+; Q4 slightly worse (spike story)
        quarter = rng.choices(QUARTERS, weights=Q_W)[0]
        worsen = 1.25 if quarter == "Q4" else 1.0
        r = rng.random()
        if r < 0.70 / worsen:
            dpd = 0
        elif r < 0.85:
            dpd = rng.randint(1, 30)
        elif r < 0.95:
            dpd = rng.randint(31, 90)
        else:
            dpd = rng.randint(91, 360)
        yield (f"LN{i:06d}", sector, region, exposure, limit, pd_score, lgd, dpd, quarter)


def main() -> Path:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=50000)
    ap.add_argument("--db", default="data/portfolio.duckdb")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    db_path = Path(args.db)
    if not db_path.is_absolute():
        # resolve relative to repo root (parent of scripts/)
        db_path = Path(__file__).resolve().parent.parent / db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    con = duckdb.connect(str(db_path))
    try:
        con.execute(
            """CREATE TABLE loans (
                loan_id VARCHAR PRIMARY KEY, sector VARCHAR, region VARCHAR,
                exposure_usd DOUBLE, credit_limit_usd DOUBLE, pd_score DOUBLE,
                lgd DOUBLE, days_past_due INTEGER, quarter VARCHAR)"""
        )
        rows = list(gen_rows(args.n, args.seed))
        con.executemany("INSERT INTO loans VALUES (?,?,?,?,?,?,?,?,?)", rows)
        con.execute("CREATE INDEX idx_loans_q ON loans(quarter)")
        n = con.execute("SELECT COUNT(*) FROM loans").fetchone()[0]
        tot = con.execute("SELECT SUM(exposure_usd) FROM loans").fetchone()[0]
        print(f"Wrote {n:,} loans -> {db_path}  (total exposure ${tot:,.2f})")
    finally:
        con.close()
    return db_path


if __name__ == "__main__":
    main()

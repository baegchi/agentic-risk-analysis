"""CLI entrypoint: runs an end-to-end demo and prints verified commentary + audit summary."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))
load_dotenv()

from src.audit import read_traces
from src.graph import run_analysis

DEFAULT_QUESTION = "Summarize Q4 sector risk concentrations and delinquency spikes vs policy limits"


def main() -> int:
    ap = argparse.ArgumentParser(description="Agentic Risk Analysis & Automated Commentary System")
    ap.add_argument("--question", default=DEFAULT_QUESTION)
    ap.add_argument("--quarter", default=None)
    ap.add_argument("--db", default=os.getenv("DB_PATH", "data/portfolio.duckdb"))
    ap.add_argument("--policy-dir", default=os.getenv("POLICY_DIR", "data/policies"))
    ap.add_argument("--audit-path", default=os.getenv("AUDIT_PATH", "logs/audit_trace.jsonl"))
    args = ap.parse_args()

    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = Path(__file__).resolve().parent / db_path
    if not db_path.exists():
        print(f"[setup] {db_path} not found — generating synthetic data (50k loans)...")
        from scripts.generate_data import main as gen

        sys.argv = ["generate_data.py", "--db", str(db_path)]
        gen()

    print(f"[run] question: {args.question}")
    final = run_analysis(args.question, args.quarter, db_path, args.policy_dir, args.audit_path)

    print("\n" + "=" * 78)
    print("VERIFIED EXECUTIVE COMMENTARY  [" + final.get("verification_status", "?") + "]")
    print("=" * 78)
    print(final.get("draft_text", "(no draft)"))
    print("=" * 78)
    m = final.get("metrics", {})
    sc = (m.get("sector_concentration") or {}).get("top_sector", {})
    dq = m.get("delinquency", {})
    print("AUDIT SUMMARY")
    print(f"  quarter               : {final.get('quarter')}")
    print(f"  planned queries       : {final.get('planned_queries')}")
    print(f"  sql statements run    : {len(final.get('sql_queries', []))}")
    print(f"  policy cited          : {final.get('policy_version_cited')}")
    print(f"  verification          : {final.get('verification_status')} "
          f"(retries={final.get('retries')}, draft_source={final.get('draft_source', 'mock')})")
    if final.get("verification_mismatches"):
        for mm in final["verification_mismatches"]:
            print(f"    - {mm}")
    print(f"  audit log             : {args.audit_path} "
          f"({len(read_traces(args.audit_path))} total runs)")
    print(f"  portfolio total (Q)   : ${float(m.get('total_exposure_usd', 0)):,.2f}")
    print(f"  top sector            : {sc.get('sector')} @ {sc.get('pct')}%")
    print(f"  delinquency 30+ (Q)   : {dq.get('delinquency_rate_30plus_pct')}% "
          f"(spike {dq.get('spike_qoq_pp')}pp vs {dq.get('compare_quarter')})")
    if final.get("verification_status") != "PASSED":
        print("\n[warn] commentary did NOT pass verification — do not distribute.")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Auditability & governance: structured JSONL trace logging."""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

DEFAULT_AUDIT_PATH = Path(__file__).resolve().parent.parent / "logs" / "audit_trace.jsonl"


class AuditTrace(BaseModel):
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    question: str = ""
    quarter: str = ""
    sql_queries: list[str] = Field(default_factory=list)
    raw_tool_outputs: dict[str, Any] = Field(default_factory=dict)
    policy_version_cited: str = ""
    verification_status: str = "PENDING"
    verification_mismatches: list[str] = Field(default_factory=list)
    retries: int = 0
    draft_text: str = ""
    llm_mode: str = "mock"
    draft_source: str = Field(default="mock", description="Which drafter really wrote the text: live or mock")


def log_run(trace: dict[str, Any], path: str | Path | None = None) -> Path:
    """Append one run trace as a single JSON line. Creates parent dirs as needed."""
    dest = Path(path) if path else Path(os.getenv("AUDIT_PATH", str(DEFAULT_AUDIT_PATH)))
    dest.parent.mkdir(parents=True, exist_ok=True)
    record = AuditTrace(**trace).model_dump()
    with open(dest, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    return dest


def read_traces(path: str | Path | None = None) -> list[dict[str, Any]]:
    p = Path(path) if path else Path(os.getenv("AUDIT_PATH", str(DEFAULT_AUDIT_PATH)))
    if not p.exists():
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out

"""Typed state schema and structured outputs (Pydantic v2)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field
from typing_extensions import TypedDict


class RiskState(TypedDict, total=False):
    question: str
    quarter: str
    planned_queries: list[str]
    metrics: dict[str, Any]
    sql_queries: list[str]
    policy_context: str
    policy_version_cited: str
    policy_thresholds: dict[str, float]
    draft: dict[str, Any]
    draft_text: str
    draft_source: str
    verification_status: Literal["PENDING", "PASSED", "FAILED"]
    verification_mismatches: list[str]
    retries: int
    trace: dict[str, Any]


class PolicyBreach(BaseModel):
    metric: str = Field(description="Which risk metric breached, e.g. sector_concentration")
    observed_value: str = Field(description="Observed value as printed")
    threshold: str = Field(description="Policy threshold as printed")
    policy_reference: str = Field(description="Policy file + version")


class RiskCommentary(BaseModel):
    """Structured executive risk commentary. Numbers MUST match SQL tool outputs exactly."""

    executive_summary: str
    sector_concentration_analysis: str
    delinquency_analysis: str
    limit_utilization_analysis: str
    policy_breaches: list[PolicyBreach] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    numbers_cited: list[str] = Field(description="Every numeric claim cited")
    policy_version: str = Field(description="Policy version cited")
    refusal: bool = Field(default=False)
    refusal_reason: str | None = None


class RefusalCommentary(BaseModel):
    refusal: Literal[True] = True
    refusal_reason: str
    policy_version: str = "none"

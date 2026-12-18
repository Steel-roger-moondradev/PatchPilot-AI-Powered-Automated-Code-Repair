"""Evidence-based patch review contract."""

from pydantic import BaseModel, ConfigDict, Field
from typing import Literal


class ReviewerResult(BaseModel):
    """Structured reviewer judgment separated from observed evidence."""

    model_config = ConfigDict(extra="forbid")

    verdict: Literal["approved", "needs_changes", "needs_human_review", "rejected"]
    correctness_concerns: list[str]
    security_concerns: list[str]
    maintainability_notes: list[str]
    test_coverage_notes: list[str]
    evidence: list[str]
    summary: str
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    risks: list[str] = Field(default_factory=list, max_length=30)
    recommendations: list[str] = Field(default_factory=list, max_length=30)

"""Structured issue-analysis contract."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class IssueAnalysis(BaseModel):
    """Validated issue understanding produced by the analyst."""

    model_config = ConfigDict(extra="forbid")

    # Existing fields — preserved
    summary: str
    problem_type: Literal[
        "bug",
        "feature",
        "refactoring",
        "documentation",
    ]
    expected_behavior: str
    acceptance_criteria: list[str]
    constraints: list[str]
    keywords: list[str]
    confidence: float = Field(ge=0, le=1)
    needs_clarification: bool

    # New fields — problem understanding
    current_behavior: str | None = None
    root_cause_hypothesis: str | None = None

    # New fields — repository retrieval
    relevant_file_paths: list[str] = Field(default_factory=list)
    relevant_symbols: list[str] = Field(default_factory=list)

    # New fields — testing
    potential_test_scenarios: list[str] = Field(default_factory=list)

    # New fields — clarification
    clarification_questions: list[str] = Field(default_factory=list)

"""Contracts for isolated sandbox test execution."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SandboxTestResult(BaseModel):
    """One bounded pytest test outcome parsed from verbose sandbox output."""

    model_config = ConfigDict(extra="forbid")

    node_id: str
    status: Literal["passed", "failed", "skipped", "error", "xfailed", "xpassed"]


class SandboxResult(BaseModel):
    """Bounded, explicit result from one sandbox execution."""

    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "passed",
        "failed",
        "timed_out",
        "infrastructure_error",
        "rejected",
    ]

    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""

    duration_ms: int = Field(default=0, ge=0)
    execution_duration_ms: int = Field(default=0, ge=0)

    timed_out: bool = False
    test_summary: str = ""
    error: str | None = None

    # Generated-test execution metadata
    generated_test_count: int = Field(default=0, ge=0)
    generated_tests_executed: bool = False

    # Parsed pytest reporting. Raw stdout/stderr remain available for diagnostics.
    test_passed_count: int = Field(default=0, ge=0)
    test_failed_count: int = Field(default=0, ge=0)
    test_skipped_count: int = Field(default=0, ge=0)
    test_error_count: int = Field(default=0, ge=0)
    test_results: list[SandboxTestResult] = Field(default_factory=list, max_length=250)

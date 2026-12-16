"""Contracts for isolated sandbox test execution."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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

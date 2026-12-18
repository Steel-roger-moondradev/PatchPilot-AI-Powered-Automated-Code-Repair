"""Canonical structured patch and diff contracts."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FileChange(BaseModel):
    """One source-grounded Python file change."""

    model_config = ConfigDict(extra="forbid")

    path: str
    operation: Literal["create", "modify"]
    rationale: str = Field(min_length=1, max_length=2000)
    original_content: str | None
    updated_content: str = Field(min_length=1)

    @field_validator("path", "rationale")
    @classmethod
    def require_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value


class PatchProposal(BaseModel):
    """Structured patch proposal produced by the fixer."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=4000)
    assumptions: list[str] = Field(default_factory=list, max_length=30)
    risks: list[str] = Field(default_factory=list, max_length=30)

    # Human-readable descriptions of additional tests.
    tests_to_add: list[str] = Field(default_factory=list, max_length=50)

    # Executable pytest source, run only in the disposable sandbox.
    generated_tests: list[str] = Field(default_factory=list, max_length=20)

    changes: list[FileChange] = Field(min_length=1, max_length=50)


class ValidationIssue(BaseModel):
    """Machine-readable deterministic validation failure."""

    model_config = ConfigDict(extra="forbid")

    code: Literal[
        "INVALID_PATH",
        "PATH_TRAVERSAL",
        "SYMLINK_NOT_ALLOWED",
        "OUTSIDE_REPOSITORY",
        "PROTECTED_PATH",
        "DUPLICATE_PATH",
        "INVALID_OPERATION",
        "SOURCE_MISMATCH",
        "TARGET_MISSING",
        "TARGET_EXISTS",
        "INVALID_ENCODING",
        "FILE_TOO_LARGE",
        "PATCH_TOO_LARGE",
        "TOO_MANY_FILES",
        "PYTHON_SYNTAX_ERROR",
        "HASH_MISMATCH",
        "REPOSITORY_INVALID",
        "IO_ERROR",
    ]
    message: str
    path: str | None = None


class PatchValidationResult(BaseModel):
    """Deterministic result of validating a patch proposal."""

    model_config = ConfigDict(extra="forbid")

    valid: bool
    errors: list[str] = Field(default_factory=list)
    issues: list[ValidationIssue] = Field(default_factory=list)
    validated_paths: list[str] = Field(default_factory=list)
    passed_checks: list[str] = Field(default_factory=list)
    patch_hash: str | None = None


class DiffResult(BaseModel):
    """Locally generated unified diff and change counts."""

    model_config = ConfigDict(extra="forbid")

    patch_hash: str
    diff_text: str
    changed_files: list[str]
    additions: int
    deletions: int

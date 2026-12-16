"""Deterministic unified diff generation for validated proposals."""

from __future__ import annotations

import difflib
from pathlib import Path

from app.config import Settings
from app.schemas.patch import DiffResult, PatchProposal, PatchValidationResult
from app.tools.patch_validator import validate_patch


def generate_diff(
    repository_path: Path,
    proposal: PatchProposal,
    *,
    validation: PatchValidationResult | None = None,
    settings: Settings | None = None,
) -> DiffResult:
    """Generate a local diff only after fresh deterministic validation.

    The optional validation is an earlier approval token. Its hash is checked
    against the current proposal, then the repository is revalidated to detect
    source changes between validation and diff generation.
    """
    approved_hash = validation.patch_hash if validation is not None else None
    if validation is not None and not validation.valid:
        raise ValueError("cannot generate a diff from an invalid proposal")

    fresh = validate_patch(
        repository_path, proposal, settings=settings, expected_hash=approved_hash
    )
    if not fresh.valid or fresh.patch_hash is None:
        raise ValueError(
            "patch validation failed before diff generation: " + "; ".join(fresh.errors)
        )

    diffs: list[str] = []
    additions = 0
    deletions = 0
    changed_files: list[str] = []
    for change in sorted(proposal.changes, key=lambda item: item.path):
        original = (
            "" if change.operation == "create" else (change.original_content or "")
        )
        old_path = "/dev/null" if change.operation == "create" else f"a/{change.path}"
        new_path = f"b/{change.path}"
        lines = list(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                change.updated_content.splitlines(keepends=True),
                fromfile=old_path,
                tofile=new_path,
                lineterm="",
            )
        )
        if lines:
            diffs.extend(lines)
            changed_files.append(change.path)
            additions += sum(
                1
                for line in lines[2:]
                if line.startswith("+") and not line.startswith("+++")
            )
            deletions += sum(
                1
                for line in lines[2:]
                if line.startswith("-") and not line.startswith("---")
            )

    return DiffResult(
        patch_hash=fresh.patch_hash,
        diff_text="\n".join(diffs),
        changed_files=changed_files,
        additions=additions,
        deletions=deletions,
    )

"""Tests for deterministic local diff generation."""

from pathlib import Path

import pytest

from app.schemas.patch import FileChange, PatchProposal
from app.tools.diff_generator import generate_diff
from app.tools.patch_validator import validate_patch


def test_diff_counts_creation_and_modification(tmp_path: Path) -> None:
    (tmp_path / "old.py").write_text("value = 1\n", encoding="utf-8")
    proposal = PatchProposal(
        summary="changes",
        assumptions=[],
        risks=[],
        tests_to_add=[],
        changes=[
            FileChange(
                path="new.py",
                operation="create",
                rationale="add",
                original_content=None,
                updated_content="one = 1\ntwo = 2\n",
            ),
            FileChange(
                path="old.py",
                operation="modify",
                rationale="change",
                original_content="value = 1\n",
                updated_content="value = 2\n",
            ),
        ],
    )

    result = generate_diff(tmp_path, proposal)

    assert result.changed_files == ["new.py", "old.py"]
    assert result.additions == 3
    assert result.deletions == 1
    assert "diff --" not in result.diff_text
    assert "--- /dev/null" in result.diff_text
    assert result.patch_hash


def test_diff_is_deterministic(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("value = 1\n", encoding="utf-8")
    proposal = PatchProposal(
        summary="same",
        assumptions=[],
        risks=[],
        tests_to_add=[],
        changes=[
            FileChange(
                path="main.py",
                operation="modify",
                rationale="same",
                original_content="value = 1\n",
                updated_content="value = 2\n",
            )
        ],
    )

    first = generate_diff(tmp_path, proposal)
    second = generate_diff(tmp_path, proposal)
    assert first == second


def test_diff_refuses_changed_proposal(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("value = 1\n", encoding="utf-8")
    proposal = PatchProposal(
        summary="change",
        assumptions=[],
        risks=[],
        tests_to_add=[],
        changes=[
            FileChange(
                path="main.py",
                operation="modify",
                rationale="update value",
                original_content="value = 1\n",
                updated_content="value = 2\n",
            )
        ],
    )
    validation = validate_patch(tmp_path, proposal)
    assert validation.valid
    proposal.changes[0].updated_content = "value = 3\n"
    with pytest.raises(ValueError, match="approved hash"):
        generate_diff(tmp_path, proposal, validation=validation)

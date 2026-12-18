"""Tests for fail-closed patch validation and deterministic hashing."""

from pathlib import Path

import pytest

from app.config import Settings
from app.schemas.patch import FileChange, PatchProposal
from app.tools.patch_validator import proposal_hash, validate_patch


def proposal(
    path: str = "src/main.py", operation: str = "modify", original: str | None = "old\n"
) -> PatchProposal:
    return PatchProposal(
        summary="Update source",
        assumptions=[],
        risks=[],
        tests_to_add=[],
        changes=[
            FileChange(
                path=path,
                operation=operation,
                rationale="Fix behavior",
                original_content=original,
                updated_content='value = "new"\n',
            )
        ],
    )


def test_valid_modification_and_creation(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "main.py").write_text("old\n", encoding="utf-8")

    modified = validate_patch(root, proposal(), settings=Settings(max_patch_bytes=1000))
    created = validate_patch(
        root,
        proposal("src/new.py", "create", None),
        settings=Settings(max_patch_bytes=1000),
    )

    assert modified.valid is True
    assert created.valid is True
    assert modified.patch_hash == proposal_hash(proposal())
    assert len(modified.passed_checks) >= 7
    assert any("original content matches" in check for check in modified.passed_checks)
    assert not (root / "src" / "new.py").exists()


@pytest.mark.parametrize(
    "change",
    [
        {"path": "README.md"},
        {"path": "../main.py"},
        {"path": "/main.py"},
        {"path": "C:/main.py"},
        {"path": "//server/main.py"},
        {"path": "tests/test_main.py"},
        {"path": "conftest.py"},
    ],
)
def test_unsafe_paths_fail_closed(tmp_path: Path, change: dict) -> None:
    result = validate_patch(tmp_path, proposal(**change), settings=Settings())
    assert result.valid is False
    assert result.patch_hash is None


def test_duplicate_mismatch_missing_and_existing_create_fail(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "main.py").write_text("current\n", encoding="utf-8")

    mismatch = validate_patch(root, proposal("main.py"), settings=Settings())
    missing = validate_patch(
        root,
        proposal("missing.py", "modify", "old\n"),
        settings=Settings(),
    )
    existing_create = validate_patch(
        root,
        proposal("main.py", "create", None),
        settings=Settings(),
    )
    duplicate = PatchProposal(
        summary="duplicate",
        assumptions=[],
        risks=[],
        tests_to_add=[],
        changes=[proposal("a.py").changes[0], proposal("a.py").changes[0]],
    )

    assert any("original content mismatch" in error for error in mismatch.errors)
    assert any("modify target does not exist" in error for error in missing.errors)
    assert any(
        "create target already exists" in error for error in existing_create.errors
    )
    assert any(
        "duplicate path" in error for error in validate_patch(root, duplicate).errors
    )


def test_limits_and_proposal_schema_are_enforced(tmp_path: Path) -> None:
    result = validate_patch(
        tmp_path,
        proposal("main.py", "create", None),
        settings=Settings(max_patch_bytes=1, max_patch_files=1),
    )
    assert result.valid is False
    assert "maximum byte count" in result.errors[0]
    with pytest.raises(ValueError):
        PatchProposal(
            summary="empty", assumptions=[], risks=[], tests_to_add=[], changes=[]
        )


def test_updated_python_syntax_is_validated(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    invalid = proposal("new_module.py", "create", None)
    invalid.changes[0].updated_content = "def broken(:\\n    pass\\n"

    result = validate_patch(root, invalid, settings=Settings())
    assert result.valid is False
    assert any(issue.code == "PYTHON_SYNTAX_ERROR" for issue in result.issues)


def test_parent_symlink_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "module.py").write_text('value = "old"\\n', encoding="utf-8")
    (root / "linked").symlink_to(outside, target_is_directory=True)

    result = validate_patch(root, proposal("linked/module.py"), settings=Settings())
    assert result.valid is False
    assert any(issue.code == "SYMLINK_NOT_ALLOWED" for issue in result.issues)


def test_approved_hash_mismatch_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    result = validate_patch(
        root,
        proposal("new_module.py", "create", None),
        settings=Settings(),
        expected_hash="0" * 64,
    )
    assert result.valid is False
    assert any(issue.code == "HASH_MISMATCH" for issue in result.issues)


def test_validation_errors_are_categorized(tmp_path: Path) -> None:
    result = validate_patch(tmp_path, proposal("../escape.py"), settings=Settings())
    assert result.valid is False
    assert result.issues[0].code == "PATH_TRAVERSAL"

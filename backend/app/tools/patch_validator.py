"""Fail-closed validation and canonical hashing for patch proposals."""

from __future__ import annotations

import ast
import hashlib
import json
import hmac
import re
import stat
from pathlib import Path, PurePosixPath

from app.config import Settings, get_settings
from app.schemas.patch import (
    PatchProposal,
    PatchValidationResult,
    ValidationIssue,
)

PROTECTED_NAMES = {"conftest.py", "pyproject.py", "setup.py"}
PROTECTED_DIRECTORIES = {"tests", "test", ".git", ".venv", "venv"}
DRIVE_PATH = re.compile(r"^[A-Za-z]:")


def canonical_proposal_bytes(proposal: PatchProposal) -> bytes:
    """Serialize a proposal once for deterministic hashes and later approval."""
    payload = proposal.model_dump(mode="json", exclude_none=False)
    return json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def proposal_hash(proposal: PatchProposal) -> str:
    """Return the canonical SHA-256 proposal hash."""
    return hashlib.sha256(canonical_proposal_bytes(proposal)).hexdigest()


def validate_patch(
    repository_path: Path,
    proposal: PatchProposal,
    *,
    settings: Settings | None = None,
    expected_hash: str | None = None,
) -> PatchValidationResult:
    """Validate a proposal without writing source files; fail closed on errors.

    expected_hash binds validation to an earlier approved proposal and detects
    mutation between review, diff generation, sandboxing, and publication.
    """
    settings = settings or get_settings()
    issues: list[ValidationIssue] = []
    paths: list[str] = []
    seen: set[str] = set()
    total_bytes = 0

    def add(code: str, message: str, path: str | None = None) -> None:
        issues.append(ValidationIssue(code=code, message=message, path=path))

    try:
        root = repository_path.expanduser().resolve(strict=True)
        if not root.is_dir():
            raise OSError("repository root is not a directory")
    except (OSError, RuntimeError):
        root = repository_path.expanduser().absolute()
        add("REPOSITORY_INVALID", "repository root is missing or inaccessible")

    current_hash = proposal_hash(proposal)
    if expected_hash is not None and not hmac.compare_digest(
        current_hash, expected_hash
    ):
        add("HASH_MISMATCH", "proposal hash differs from the approved hash")

    if not proposal.changes:
        add("INVALID_OPERATION", "proposal must contain at least one change")
    if len(proposal.changes) > settings.max_patch_files:
        add("TOO_MANY_FILES", "proposal exceeds maximum file count")

    for change in proposal.changes:
        normalized = _validate_path(change.path, add)
        if normalized is None:
            continue
        if normalized in seen:
            add("DUPLICATE_PATH", f"duplicate path: {normalized}", normalized)
            continue
        seen.add(normalized)
        paths.append(normalized)

        target = root.joinpath(*normalized.split("/"))
        # Inspect every existing component with lstat: checking only the final
        # path misses parent symlinks that redirect writes outside the repo.
        if _contains_symlink(root, target):
            add(
                "SYMLINK_NOT_ALLOWED",
                f"path contains a symlink component: {normalized}",
                normalized,
            )
            continue
        try:
            target.resolve(strict=False).relative_to(root)
        except (ValueError, RuntimeError):
            add(
                "OUTSIDE_REPOSITORY",
                f"path escapes repository: {normalized}",
                normalized,
            )
            continue

        try:
            updated_size = len(change.updated_content.encode("utf-8", errors="strict"))
            original_size = (
                len(change.original_content.encode("utf-8", errors="strict"))
                if change.original_content is not None
                else 0
            )
        except UnicodeEncodeError:
            add("INVALID_ENCODING", "content is not valid UTF-8", normalized)
            continue

        if updated_size > settings.max_file_bytes:
            add("FILE_TOO_LARGE", "updated file exceeds maximum file size", normalized)
        total_bytes += updated_size + original_size

        if change.operation == "create":
            if change.original_content is not None:
                add(
                    "INVALID_OPERATION",
                    f"create operation must not include original content: {normalized}",
                    normalized,
                )
            if target.exists() or target.is_symlink():
                add(
                    "TARGET_EXISTS",
                    f"create target already exists: {normalized}",
                    normalized,
                )
        elif change.operation == "modify":
            if change.original_content is None:
                add(
                    "INVALID_OPERATION",
                    f"modify operation requires original content: {normalized}",
                    normalized,
                )
            elif not target.is_file():
                add(
                    "TARGET_MISSING",
                    f"modify target does not exist: {normalized}",
                    normalized,
                )
            else:
                try:
                    if target.stat().st_size > settings.max_file_bytes:
                        add(
                            "FILE_TOO_LARGE",
                            "original file exceeds maximum file size",
                            normalized,
                        )
                    current = target.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    add(
                        "INVALID_ENCODING",
                        f"target is not UTF-8 text: {normalized}",
                        normalized,
                    )
                except OSError:
                    add(
                        "IO_ERROR",
                        f"modify target is unreadable: {normalized}",
                        normalized,
                    )
                else:
                    if current != change.original_content:
                        add(
                            "SOURCE_MISMATCH",
                            f"original content mismatch: {normalized}",
                            normalized,
                        )
        else:
            add(
                "INVALID_OPERATION",
                f"unsupported operation: {change.operation}",
                normalized,
            )

        # This product modifies Python source only. Parsing does not execute it.
        try:
            ast.parse(change.updated_content, filename=normalized, type_comments=True)
        except (SyntaxError, ValueError, TypeError, RecursionError) as exc:
            add(
                "PYTHON_SYNTAX_ERROR",
                f"updated Python source is invalid: {exc}",
                normalized,
            )

    if total_bytes > settings.max_patch_bytes:
        add("PATCH_TOO_LARGE", "proposal exceeds maximum byte count")

    return PatchValidationResult(
        valid=not issues,
        errors=[issue.message for issue in issues],
        issues=issues,
        validated_paths=paths if not issues else [],
        patch_hash=current_hash if not issues else None,
    )


def _contains_symlink(root: Path, target: Path) -> bool:
    """Return True if any existing component below root is a symlink."""
    try:
        relative = target.relative_to(root)
    except ValueError:
        return True
    current = root
    for part in relative.parts:
        current = current / part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            # Once a component is missing, later components cannot exist
            # through the ordinary path; target.resolve is checked separately.
            break
        except OSError:
            return True
        if stat.S_ISLNK(mode):
            return True
    return False


def _validate_path(path: str, add) -> str | None:
    if (
        not isinstance(path, str)
        or not path
        or "\x00" in path
        or "\\" in path
        or DRIVE_PATH.match(path)
        or path.startswith("//")
    ):
        add("INVALID_PATH", f"invalid repository-relative path: {path!r}")
        return None
    raw_parts = path.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        code = "PATH_TRAVERSAL" if ".." in raw_parts else "INVALID_PATH"
        add(code, f"invalid repository-relative path: {path!r}")
        return None
    pure = PurePosixPath(path)
    if pure.is_absolute() or pure.suffix.lower() != ".py":
        add(
            "INVALID_PATH",
            f"only repository-relative Python paths are allowed: {path!r}",
        )
        return None
    if (
        any(part.casefold() in PROTECTED_DIRECTORIES for part in pure.parts)
        or pure.name.casefold() in PROTECTED_NAMES
        or pure.name.casefold().startswith("test_")
        or pure.name.casefold().endswith("_test.py")
    ):
        add("PROTECTED_PATH", f"protected path: {path}", path)
        return None
    normalized = pure.as_posix()
    if normalized != path:
        add("INVALID_PATH", f"path is not canonical: {path!r}")
        return None
    return normalized

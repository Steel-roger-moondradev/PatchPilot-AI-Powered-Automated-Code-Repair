"""Disposable Docker sandbox for applying and testing validated proposals."""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

from app.config import Settings, get_settings
from app.schemas.patch import PatchProposal
from app.schemas.sandbox import SandboxResult, SandboxTestResult
from app.tools.patch_validator import validate_patch

MAX_OUTPUT_CHARS = 12_000
MAX_GENERATED_TESTS = 20
MAX_GENERATED_TEST_FILE_CHARS = 10_000
MAX_GENERATED_TEST_TOTAL_CHARS = 100_000
SANDBOX_IMAGE = "patchpilot-sandbox:latest"


class DockerRunner(Protocol):
    """Small interface that keeps Docker execution replaceable in tests."""

    def run(
        self, arguments: list[str], *, timeout: int
    ) -> subprocess.CompletedProcess[str]: ...


class SubprocessDockerRunner:
    """Docker CLI runner with no shell interpretation."""

    def run(
        self, arguments: list[str], *, timeout: int
    ) -> subprocess.CompletedProcess[str]:
        command = ["docker", *arguments]
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=False,
            shell=False,
        )
        stdout_buffer = bytearray()
        stderr_buffer = bytearray()
        readers = [
            threading.Thread(
                target=_drain_bounded, args=(process.stdout, stdout_buffer), daemon=True
            ),
            threading.Thread(
                target=_drain_bounded, args=(process.stderr, stderr_buffer), daemon=True
            ),
        ]
        for reader in readers:
            reader.start()
        try:
            return_code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            for reader in readers:
                reader.join(timeout=2)
            # Killing the Docker CLI does not necessarily stop the container.
            # Force-remove the named container before propagating the timeout.
            container_name = _container_name(arguments)
            if container_name:
                try:
                    subprocess.run(
                        ["docker", "rm", "--force", container_name],
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=10,
                        shell=False,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    pass
            raise subprocess.TimeoutExpired(
                command,
                timeout,
                output=bytes(stdout_buffer),
                stderr=bytes(stderr_buffer),
            )
        finally:
            for reader in readers:
                reader.join(timeout=2)
        return subprocess.CompletedProcess(
            command,
            return_code,
            stdout_buffer.decode("utf-8", errors="replace"),
            stderr_buffer.decode("utf-8", errors="replace"),
        )


class SandboxService:
    """Create isolated copies, apply validated changes, and run fixed tests."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        runner: DockerRunner | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.runner = runner or SubprocessDockerRunner()
        self.workspace_root = Path(self.settings.workspace_root).expanduser().resolve()
        self.workspace_root.mkdir(parents=True, exist_ok=True)

    def execute(
        self,
        repository_path: Path,
        proposal: PatchProposal,
    ) -> SandboxResult:
        started = time.monotonic()
        workspace: Path | None = None
        result: SandboxResult | None = None
        try:
            source = repository_path.expanduser().resolve()
            if not source.is_dir():
                result = self._result(
                    started,
                    status="rejected",
                    error="repository path is not a directory",
                )
            else:
                workspace = self._create_workspace()
                self._copy_repository(source, workspace)
                result = self._execute_in_workspace(workspace, proposal, started)
        except (OSError, ValueError) as exc:
            result = self._result(
                started,
                status="infrastructure_error",
                error=f"sandbox setup failed: {exc}",
            )
        except Exception as exc:
            # Fail closed for unexpected runner or setup failures, but always
            # reach the cleanup block below. Do not leak exception details
            # beyond the bounded error field.
            result = self._result(
                started,
                status="infrastructure_error",
                error=f"sandbox execution error: {type(exc).__name__}: {exc}",
            )
        finally:
            if workspace is not None:
                try:
                    shutil.rmtree(workspace)
                except OSError as exc:
                    cleanup_error = f"sandbox workspace cleanup failed: {exc}"
                    if result is None:
                        result = self._result(
                            started, status="infrastructure_error", error=cleanup_error
                        )
                    else:
                        result = result.model_copy(
                            update={
                                "status": "infrastructure_error",
                                "error": (
                                    f"{result.error}; {cleanup_error}"
                                    if result.error
                                    else cleanup_error
                                ),
                            }
                        )
        assert result is not None
        return result

    def _execute_in_workspace(
        self,
        workspace: Path,
        proposal: PatchProposal,
        started: float,
    ) -> SandboxResult:
        validation = validate_patch(workspace, proposal, settings=self.settings)
        if not validation.valid:
            return self._result(
                started,
                status="rejected",
                error="patch validation failed: " + "; ".join(validation.errors),
            )
        # Bind the apply step to the exact proposal validated above. The
        # second validation catches workspace changes before any file is written.
        self._apply_patch(workspace, proposal, expected_hash=validation.patch_hash)
        try:
            generated_test_count = self._write_generated_tests(workspace, proposal)
        except ValueError as exc:
            return self._result(
                started,
                status="rejected",
                error=f"generated test validation failed: {exc}",
            )

        arguments = self.build_docker_arguments(workspace)
        execution_started = time.monotonic()
        try:
            completed = self.runner.run(
                arguments,
                timeout=self.settings.sandbox_timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            return self._result(
                started,
                status="timed_out",
                stdout=_as_text(exc.stdout or exc.output or ""),
                stderr=_as_text(exc.stderr or ""),
                timed_out=True,
                execution_duration_ms=int(
                    (time.monotonic() - execution_started) * 1000
                ),
                error="sandbox execution timed out",
                generated_test_count=generated_test_count,
                generated_tests_executed=generated_test_count > 0,
            )
        except (FileNotFoundError, OSError) as exc:
            return self._result(
                started,
                status="infrastructure_error",
                execution_duration_ms=int(
                    (time.monotonic() - execution_started) * 1000
                ),
                error=f"sandbox infrastructure unavailable: {exc}",
                generated_test_count=generated_test_count,
                generated_tests_executed=generated_test_count > 0,
            )
        execution_duration_ms = int((time.monotonic() - execution_started) * 1000)
        stdout = _truncate(completed.stdout or "")
        stderr = _truncate(completed.stderr or "")
        # Docker reserves 125-127 for daemon/CLI/command-launch failures.
        # 137 indicates SIGKILL (commonly an OOM kill), not a pytest assertion.
        if completed.returncode in {125, 126, 127, 137}:
            return self._result(
                started,
                status="infrastructure_error",
                exit_code=completed.returncode,
                stdout=stdout,
                stderr=stderr,
                execution_duration_ms=execution_duration_ms,
                error="Docker could not complete the sandbox container",
                generated_test_count=generated_test_count,
                generated_tests_executed=generated_test_count > 0,
            )
        passed = completed.returncode == 0
        test_report = _parse_pytest_report(stdout, stderr)
        return self._result(
            started,
            status="passed" if passed else "failed",
            exit_code=completed.returncode,
            stdout=stdout,
            stderr=stderr,
            execution_duration_ms=execution_duration_ms,
            test_summary=_summary(completed.returncode, stdout, stderr),
            error=None if passed else "sandbox tests failed",
            generated_test_count=generated_test_count,
            generated_tests_executed=generated_test_count > 0,
            **test_report,
        )

    @staticmethod
    def _write_generated_tests(workspace: Path, proposal: PatchProposal) -> int:
        """Validate all generated tests before staging any of them."""

        generated_tests = proposal.generated_tests or []
        if not generated_tests:
            return 0

        # Validate count, types and per-file limits before calculating totals.
        # This also prevents malformed values from escaping as TypeError.
        if len(generated_tests) > MAX_GENERATED_TESTS:
            raise ValueError("too many generated test modules")

        total_chars = 0
        validated_sources: list[str] = []

        for index, source in enumerate(generated_tests):
            if not isinstance(source, str) or not source.strip():
                raise ValueError(f"generated test {index} is empty")

            source_chars = len(source)
            if source_chars > MAX_GENERATED_TEST_FILE_CHARS:
                raise ValueError(
                    f"generated test {index} exceeds the file size limit "
                    f"({source_chars} > {MAX_GENERATED_TEST_FILE_CHARS} characters)"
                )

            total_chars += source_chars
            if total_chars > MAX_GENERATED_TEST_TOTAL_CHARS:
                raise ValueError(
                    "generated tests exceed the total size limit "
                    f"({total_chars} > {MAX_GENERATED_TEST_TOTAL_CHARS} characters)"
                )

            try:
                ast.parse(source, filename=f"test_generated_{index}.py")
            except SyntaxError as exc:
                raise ValueError(
                    f"generated test {index} has invalid Python syntax: {exc.msg}"
                ) from exc

            validated_sources.append(source)

        # Only create files after every generated test has passed validation.
        # Never accept model-supplied paths.
        generated_dir = workspace / f"patchpilot_generated_tests_{uuid4().hex[:8]}"
        generated_dir.mkdir(parents=False, exist_ok=False)

        for index, source in enumerate(validated_sources):
            target = generated_dir / f"test_generated_{index}.py"
            target.write_text(source, encoding="utf-8", newline="")

        return len(validated_sources)

    def build_docker_arguments(self, workspace: Path) -> list[str]:
        """Build a fixed, restricted Docker command for a host-side worker."""

        resolved = workspace.resolve()
        resolved.relative_to(self.workspace_root)
        container_name = f"patchpilot-sandbox-{uuid4().hex[:12]}"
        # The worker sees the workspace inside its Linux container, but the
        # Docker daemon runs on the host and needs the host-side bind source.
        host_workspace_root = os.environ.get("SANDBOX_HOST_WORKSPACE_ROOT")
        if not host_workspace_root:
            raise RuntimeError("SANDBOX_HOST_WORKSPACE_ROOT is not configured")

        relative_workspace = resolved.relative_to(self.workspace_root)
        # Docker Desktop accepts forward-slash absolute Windows paths.
        host_source = (Path(host_workspace_root) / relative_workspace).as_posix()
        return [
            "run",
            "--rm",
            "--name",
            container_name,
            "--init",
            "--network",
            "none",
            "--cpus",
            "1.0",
            "--memory",
            "512m",
            "--memory-swap",
            "512m",
            "--pids-limit",
            "128",
            "--read-only",
            "--user",
            "10001:10001",
            "--security-opt",
            "no-new-privileges:true",
            "--cap-drop",
            "ALL",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m,uid=10001,gid=10001,mode=1777",
            "--env",
            "HOME=/tmp",
            "--env",
            "PYTHONDONTWRITEBYTECODE=1",
            "--mount",
            f"type=bind,source={host_source},target=/workspace,readonly",
            "--workdir",
            "/workspace",
            SANDBOX_IMAGE,
            "-m",
            "pytest",
            "-v",
            "-p",
            "no:cacheprovider",
            *self._generated_test_arguments(resolved),
        ]

    @staticmethod
    def _generated_test_arguments(workspace: Path) -> list[str]:
        """Pass generated tests explicitly without collecting them twice."""

        arguments: list[str] = []
        for directory in sorted(workspace.glob("patchpilot_generated_tests_*")):
            if not directory.is_dir():
                continue
            arguments.append(f"--ignore={directory.name}")
            arguments.extend(
                f"{directory.name}/{path.name}"
                for path in sorted(directory.glob("test_generated_*.py"))
            )
        return arguments

    def _create_workspace(self) -> Path:
        workspace = (self.workspace_root / uuid4().hex).resolve()
        workspace.relative_to(self.workspace_root)
        workspace.mkdir(parents=True, exist_ok=False)
        return workspace

    @staticmethod
    def _copy_repository(source: Path, workspace: Path) -> None:
        """Copy source while excluding VCS metadata, caches and host secrets."""

        excluded_names = {
            ".git",
            ".env",
            ".ssh",
            ".aws",
            ".azure",
            ".kube",
            ".gnupg",
            ".docker",
            ".netrc",
            ".npmrc",
            ".pypirc",
            ".git-credentials",
            ".venv",
            "venv",
            "node_modules",
            "__pycache__",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            ".tox",
            ".nox",
        }
        excluded_prefixes = (".env.",)

        for current, directories, files in os.walk(source):
            for name in [*directories, *files]:
                if Path(current, name).is_symlink():
                    raise ValueError("source repository contains a symlink")

        def ignore(_directory: str, names: list[str]) -> set[str]:
            return {
                name
                for name in names
                if name in excluded_names or name.startswith(excluded_prefixes)
            }

        for item in source.iterdir():
            if ignore(str(source), [item.name]):
                continue
            destination = workspace / item.name
            if item.is_symlink():
                raise ValueError("source repository contains a symlink")
            if item.is_dir():
                shutil.copytree(item, destination, symlinks=False, ignore=ignore)
            else:
                shutil.copy2(item, destination)

    def _apply_patch(
        self,
        workspace: Path,
        proposal: PatchProposal,
        *,
        expected_hash: str | None = None,
    ) -> None:
        # Revalidate immediately before application, including original source,
        # path containment, symlinks, syntax, limits and the approved hash.
        validation = validate_patch(
            workspace, proposal, settings=self.settings, expected_hash=expected_hash
        )
        if not validation.valid:
            raise ValueError(
                "patch revalidation failed before apply: "
                + "; ".join(validation.errors)
            )

        for change in proposal.changes:
            target = workspace.joinpath(*change.path.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            # Exclusive creation prevents a create operation from overwriting
            # a file that appeared after validation.
            if change.operation == "create":
                descriptor = os.open(
                    target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644
                )
                with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                    stream.write(change.updated_content)
            else:
                if target.is_symlink():
                    raise ValueError(
                        f"refusing to write through symlink: {change.path}"
                    )
                descriptor = os.open(
                    target, os.O_WRONLY | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
                )
                with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                    stream.write(change.updated_content)

    def _result(
        self,
        started: float,
        *,
        status: str,
        exit_code: int | None = None,
        stdout: str = "",
        stderr: str = "",
        timed_out: bool = False,
        execution_duration_ms: int = 0,
        test_summary: str = "",
        error: str | None = None,
        generated_test_count: int = 0,
        generated_tests_executed: bool = False,
        test_passed_count: int = 0,
        test_failed_count: int = 0,
        test_skipped_count: int = 0,
        test_error_count: int = 0,
        test_results: list[SandboxTestResult] | None = None,
    ) -> SandboxResult:
        return SandboxResult(
            status=status,
            exit_code=exit_code,
            stdout=_truncate(stdout),
            stderr=_truncate(stderr),
            duration_ms=max(0, int((time.monotonic() - started) * 1000)),
            execution_duration_ms=max(0, execution_duration_ms),
            timed_out=timed_out,
            test_summary=test_summary,
            error=error,
            generated_test_count=generated_test_count,
            generated_tests_executed=generated_tests_executed,
            test_passed_count=test_passed_count,
            test_failed_count=test_failed_count,
            test_skipped_count=test_skipped_count,
            test_error_count=test_error_count,
            test_results=test_results or [],
        )


def _as_text(output: str | bytes) -> str:
    return (
        output.decode("utf-8", errors="replace")
        if isinstance(output, bytes)
        else output
    )


def _truncate(output: str) -> str:
    if len(output) <= MAX_OUTPUT_CHARS:
        return output
    return output[:MAX_OUTPUT_CHARS] + "\n...[output truncated]..."



_PYTEST_CASE_RE = re.compile(
    r"^(?P<node>.+?)\s+(?P<status>PASSED|FAILED|SKIPPED|ERROR|XFAIL|XPASS)(?:\s+\[.*\])?$",
    re.IGNORECASE,
)
_PYTEST_COUNT_RE = re.compile(
    r"(?P<count>\d+)\s+(?P<status>passed|failed|skipped|errors?|xfailed|xpassed)",
    re.IGNORECASE,
)


def _parse_pytest_report(stdout: str, stderr: str) -> dict[str, Any]:
    """Extract bounded individual test outcomes and summary counts from pytest."""
    output = f"{stdout or ''}\n{stderr or ''}"
    cases: list[SandboxTestResult] = []
    for line in output.splitlines():
        match = _PYTEST_CASE_RE.match(line.strip())
        if not match:
            continue
        status = match.group("status").lower()
        cases.append(
            SandboxTestResult(
                node_id=match.group("node").strip()[:500],
                status=status,
            )
        )
        if len(cases) >= 250:
            break

    counts = {
        "test_passed_count": 0,
        "test_failed_count": 0,
        "test_skipped_count": 0,
        "test_error_count": 0,
    }
    for match in _PYTEST_COUNT_RE.finditer(output):
        status = match.group("status").lower()
        key = {
            "passed": "test_passed_count",
            "failed": "test_failed_count",
            "skipped": "test_skipped_count",
            "error": "test_error_count",
            "errors": "test_error_count",
            "xfailed": "test_skipped_count",
            "xpassed": "test_passed_count",
        }[status]
        counts[key] = int(match.group("count"))

    if not any(counts.values()) and cases:
        for case in cases:
            key = {
                "passed": "test_passed_count",
                "failed": "test_failed_count",
                "skipped": "test_skipped_count",
                "error": "test_error_count",
                "xfailed": "test_skipped_count",
                "xpassed": "test_passed_count",
            }[case.status]
            counts[key] += 1

    return {**counts, "test_results": cases}

def _summary(exit_code: int, stdout: str, stderr: str) -> str:
    output = (stdout or stderr).strip().splitlines()
    return output[-1] if output else f"pytest exited with code {exit_code}"


def _drain_bounded(stream, destination: bytearray) -> None:
    """Drain a pipe fully while retaining at most MAX_OUTPUT_CHARS + 1 bytes."""
    if stream is None:
        return
    limit = MAX_OUTPUT_CHARS + 1
    while True:
        chunk = stream.read(4096)
        if not chunk:
            break
        remaining = limit - len(destination)
        if remaining > 0:
            destination.extend(chunk[:remaining])


def _container_name(arguments: list[str]) -> str | None:
    try:
        index = arguments.index("--name")
        return arguments[index + 1]
    except (ValueError, IndexError):
        return None

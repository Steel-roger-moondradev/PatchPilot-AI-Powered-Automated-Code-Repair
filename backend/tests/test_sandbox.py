"""Offline tests for disposable Docker sandbox execution."""

import subprocess

import pytest

from app.config import Settings
from app.schemas.patch import FileChange, PatchProposal
from app.services.sandbox import MAX_OUTPUT_CHARS, SandboxService


@pytest.fixture(autouse=True)
def configure_sandbox_host_workspace_root(tmp_path, monkeypatch):
    """Configure a temporary host path for offline tests using FakeRunner.

    This does not change production sandbox configuration or execute Docker.
    """
    monkeypatch.setenv("SANDBOX_HOST_WORKSPACE_ROOT", str(tmp_path))
    
def proposal(
    original: str = "value = 1\n",
    updated: str = "value = 2\n",
    generated_tests: list[str] | None = None,
) -> PatchProposal:
    return PatchProposal(
        summary="change value",
        assumptions=[],
        risks=[],
        tests_to_add=[],
        generated_tests=generated_tests or [],
        changes=[
            FileChange(
                path="main.py",
                operation="modify",
                rationale="update value",
                original_content=original,
                updated_content=updated,
            )
        ],
    )


class FakeRunner:
    def __init__(self, completed=None, error=None):
        self.completed = completed
        self.error = error
        self.arguments = None

    def run(self, arguments, *, timeout):
        self.arguments = arguments
        if self.error is not None:
            raise self.error
        return self.completed


def service(tmp_path, runner):
    return SandboxService(
        Settings(workspace_root=str(tmp_path / "workspaces")),
        runner=runner,
    )


def repository(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "main.py").write_text("value = 1\n", encoding="utf-8")
    return root


def test_passed_run_uses_fixed_restricted_command_and_cleans_workspace(tmp_path):
    runner = FakeRunner(subprocess.CompletedProcess([], 0, "1 passed\n", ""))
    sandbox = service(tmp_path, runner)
    source = repository(tmp_path)

    result = sandbox.execute(source, proposal())

    assert result.status == "passed"
    assert result.exit_code == 0
    assert result.timed_out is False
    assert list((tmp_path / "workspaces").iterdir()) == []
    assert source.joinpath("main.py").read_text(encoding="utf-8") == "value = 1\n"
    assert "--network" in runner.arguments
    assert runner.arguments[runner.arguments.index("--network") + 1] == "none"
    mount = runner.arguments[runner.arguments.index("--mount") + 1]

    assert mount.startswith("type=bind,source=")
    assert mount.endswith(",target=/workspace,readonly")
    assert "--user" in runner.arguments
    assert runner.arguments[runner.arguments.index("--user") + 1] == "10001:10001"
    assert "--cap-drop" in runner.arguments
    assert runner.arguments[runner.arguments.index("--cap-drop") + 1] == "ALL"
    assert "no-new-privileges:true" in runner.arguments
    assert "--memory-swap" in runner.arguments
    assert "docker.sock" not in " ".join(runner.arguments)
    assert "GROQ_API_KEY" not in " ".join(runner.arguments)
    assert runner.arguments[-5:] == ["-m", "pytest", "-v", "-p", "no:cacheprovider"]


def test_failed_run_preserves_exit_code_and_output(tmp_path):
    runner = FakeRunner(subprocess.CompletedProcess([], 1, "2 failed\n", "failure"))
    result = service(tmp_path, runner).execute(repository(tmp_path), proposal())

    assert result.status == "failed"
    assert result.exit_code == 1
    assert result.error == "sandbox tests failed"
    assert result.test_summary == "2 failed"
    assert result.execution_duration_ms >= 0


def test_timeout_is_explicit_and_cleanup_runs(tmp_path):
    runner = FakeRunner(error=subprocess.TimeoutExpired(["docker"], 1))
    result = service(tmp_path, runner).execute(repository(tmp_path), proposal())

    assert result.status == "timed_out"
    assert result.timed_out is True
    assert result.exit_code is None
    assert list((tmp_path / "workspaces").iterdir()) == []


def test_docker_unavailable_is_infrastructure_error(tmp_path):
    result = service(tmp_path, FakeRunner(error=FileNotFoundError("docker"))).execute(
        repository(tmp_path), proposal()
    )

    assert result.status == "infrastructure_error"
    assert result.exit_code is None
    assert "unavailable" in result.error


def test_invalid_patch_is_rejected_without_runner_call(tmp_path):
    runner = FakeRunner(subprocess.CompletedProcess([], 0, "", ""))
    invalid = proposal(original="wrong\n")
    result = service(tmp_path, runner).execute(repository(tmp_path), invalid)

    assert result.status == "rejected"
    assert runner.arguments is None


def test_output_is_bounded(tmp_path):
    runner = FakeRunner(
        subprocess.CompletedProcess([], 1, "x" * (MAX_OUTPUT_CHARS + 10), "")
    )
    result = service(tmp_path, runner).execute(repository(tmp_path), proposal())

    assert len(result.stdout) <= MAX_OUTPUT_CHARS + len("\n...[output truncated]...")
    assert "output truncated" in result.stdout


def test_workspace_paths_are_contained(tmp_path):
    sandbox = service(tmp_path, FakeRunner())
    outside = tmp_path / "outside"
    outside.mkdir()

    import pytest

    with pytest.raises(ValueError):
        sandbox.build_docker_arguments(outside)


def test_docker_container_exit_codes_are_infrastructure_errors(tmp_path):
    runner = FakeRunner(
        subprocess.CompletedProcess([], 125, "", "Cannot connect to the Docker daemon")
    )
    result = service(tmp_path, runner).execute(repository(tmp_path), proposal())

    assert result.status == "infrastructure_error"
    assert result.exit_code == 125
    assert list((tmp_path / "workspaces").iterdir()) == []


def test_unexpected_runner_error_still_cleans_workspace(tmp_path):
    runner = FakeRunner(error=RuntimeError("unexpected runner error"))
    result = service(tmp_path, runner).execute(repository(tmp_path), proposal())

    assert result.status == "infrastructure_error"
    assert "RuntimeError" in result.error
    assert list((tmp_path / "workspaces").iterdir()) == []


def test_workspace_copy_excludes_environment_files_and_credentials(tmp_path):
    source = repository(tmp_path)
    (source / ".env").write_text("SECRET=value", encoding="utf-8")
    (source / ".env.production").write_text("SECRET=value", encoding="utf-8")
    (source / ".git-credentials").write_text("token", encoding="utf-8")
    (source / "test_data.py").write_text("value = 1", encoding="utf-8")
    sandbox = service(tmp_path, FakeRunner())
    workspace = sandbox._create_workspace()
    try:
        sandbox._copy_repository(source, workspace)
        assert not (workspace / ".env").exists()
        assert not (workspace / ".env.production").exists()
        assert not (workspace / ".git-credentials").exists()
        assert (workspace / "test_data.py").exists()
    finally:
        import shutil

        shutil.rmtree(workspace)


def test_docker_timeout_force_removes_named_container(monkeypatch):
    from app.services.sandbox import SubprocessDockerRunner

    calls = []

    import io

    class FakeProcess:
        def __init__(self, *args, **kwargs):
            self.stdout = io.BytesIO(b"partial stdout")
            self.stderr = io.BytesIO(b"partial stderr")
            self.wait_calls = 0

        def wait(self, timeout=None):
            self.wait_calls += 1
            if self.wait_calls == 1:
                raise subprocess.TimeoutExpired(["docker", "run"], timeout)
            return 0

        def kill(self):
            calls.append(["kill"])

    def fake_popen(*args, **kwargs):
        return FakeProcess()

    def fake_run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(subprocess, "run", fake_run)
    args = ["run", "--name", "patchpilot-sandbox-test", "--rm"]
    import pytest

    with pytest.raises(subprocess.TimeoutExpired) as timeout_error:
        SubprocessDockerRunner().run(args, timeout=1)

    assert timeout_error.value.output == b"partial stdout"
    assert timeout_error.value.stderr == b"partial stderr"
    assert ["docker", "rm", "--force", "patchpilot-sandbox-test"] in calls


def test_generated_tests_are_staged_and_reported(tmp_path):
    runner = FakeRunner(subprocess.CompletedProcess([], 0, "2 passed\n", ""))
    sandbox = service(tmp_path, runner)
    source = repository(tmp_path)
    generated = "def test_generated_behavior():\n    assert 2 + 2 == 4\n"

    result = sandbox.execute(
        source,
        proposal(generated_tests=[generated]),
    )

    assert result.status == "passed"
    assert result.generated_test_count == 1
    assert result.generated_tests_executed is True
    assert any(
        arg.startswith("--ignore=patchpilot_generated_tests_")
        for arg in runner.arguments
    )
    assert any("/test_generated_0.py" in arg for arg in runner.arguments)
    assert list((tmp_path / "workspaces").iterdir()) == []


def test_generated_test_syntax_error_is_rejected_before_docker(tmp_path):
    runner = FakeRunner(subprocess.CompletedProcess([], 0, "", ""))
    result = service(tmp_path, runner).execute(
        repository(tmp_path),
        proposal(generated_tests=["def test_invalid(:\n    pass\n"]),
    )

    assert result.status == "rejected"
    assert "generated test validation failed" in result.error
    assert "invalid Python syntax" in result.error
    assert runner.arguments is None
    assert list((tmp_path / "workspaces").iterdir()) == []


def test_generated_test_size_limit_is_rejected(tmp_path):
    runner = FakeRunner(subprocess.CompletedProcess([], 0, "", ""))
    result = service(tmp_path, runner).execute(
        repository(tmp_path),
        proposal(generated_tests=["x" * 10_001]),
    )

    assert result.status == "rejected"
    assert "size limit" in result.error
    assert runner.arguments is None


def test_empty_generated_tests_keep_existing_behavior(tmp_path):
    runner = FakeRunner(subprocess.CompletedProcess([], 0, "1 passed\n", ""))
    result = service(tmp_path, runner).execute(repository(tmp_path), proposal())

    assert result.status == "passed"
    assert result.generated_test_count == 0
    assert result.generated_tests_executed is False
    assert runner.arguments[-5:] == ["-m", "pytest", "-v", "-p", "no:cacheprovider"]



def test_verbose_pytest_output_is_parsed_into_individual_results(tmp_path):
    output = (
        "tests/test_math.py::test_add PASSED [ 33%]\n"
        "tests/test_math.py::test_divide FAILED [ 66%]\n"
        "tests/test_math.py::test_zero SKIPPED [100%]\n"
        "========================= 1 failed, 1 passed, 1 skipped in 0.12s =========================\n"
    )
    runner = FakeRunner(subprocess.CompletedProcess([], 1, output, ""))
    result = service(tmp_path, runner).execute(repository(tmp_path), proposal())

    assert result.test_passed_count == 1
    assert result.test_failed_count == 1
    assert result.test_skipped_count == 1
    assert [item.status for item in result.test_results] == [
        "passed",
        "failed",
        "skipped",
    ]
    assert result.test_results[1].node_id == "tests/test_math.py::test_divide"



def test_verbose_pytest_output_is_parsed_into_individual_results(tmp_path):
    output = (
        "tests/test_math.py::test_add PASSED [ 33%]\n"
        "tests/test_math.py::test_divide FAILED [ 66%]\n"
        "tests/test_math.py::test_zero SKIPPED [100%]\n"
        "========================= 1 failed, 1 passed, 1 skipped in 0.12s =========================\n"
    )
    runner = FakeRunner(subprocess.CompletedProcess([], 1, output, ""))
    result = service(tmp_path, runner).execute(repository(tmp_path), proposal())

    assert result.test_passed_count == 1
    assert result.test_failed_count == 1
    assert result.test_skipped_count == 1
    assert [item.status for item in result.test_results] == [
        "passed",
        "failed",
        "skipped",
    ]
    assert result.test_results[1].node_id == "tests/test_math.py::test_divide"

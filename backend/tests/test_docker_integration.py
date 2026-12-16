
"""Real Docker sandbox smoke test, enabled by RUN_DOCKER_INTEGRATION=1."""

import os
from pathlib import Path

import pytest

from app.config import get_settings
from app.schemas.patch import FileChange, PatchProposal
from app.services.sandbox import SandboxService


pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DOCKER_INTEGRATION") != "1",
    reason="set RUN_DOCKER_INTEGRATION=1 after building patchpilot-sandbox:latest",
)


def test_real_sandbox_runs_fixed_pytest_command(tmp_path: Path):
    repository = tmp_path / "repository"
    repository.mkdir()

    (repository / "calculator.py").write_text(
        "def add(a, b):\n    return a + b\n",
        encoding="utf-8",
    )
    (repository / "test_calculator.py").write_text(
        "from calculator import add\n\n"
        "def test_add():\n"
        "    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )

    proposal = PatchProposal(
        summary="No-op validated change",
        assumptions=[],
        risks=[],
        tests_to_add=[],
        changes=[
            FileChange(
                path="calculator.py",
                operation="modify",
                rationale="Keep implementation unchanged for sandbox smoke test",
                original_content="def add(a, b):\n    return a + b\n",
                updated_content="def add(a, b):\n    return b + a\n",
            )
        ],
    )

    settings = get_settings()
    service = SandboxService(settings)

    result = service.execute(repository, proposal)

    assert result.status == "passed", (
        f"Sandbox failed: exit_code={result.exit_code}\n"
        f"stdout:\n{result.stdout}\n"
        f"stderr:\n{result.stderr}\n"
        f"error={result.error}"
    )
    assert result.exit_code == 0
    assert result.execution_duration_ms >= 0

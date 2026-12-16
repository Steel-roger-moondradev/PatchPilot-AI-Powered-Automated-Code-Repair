"""Offline tests for repository-local dependency graph construction."""

from pathlib import Path

import pytest

from app.agents.retrieval import build_dependency_graph, build_index
from app.config import Settings


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        repository_root=str(tmp_path / "repositories"),
        max_file_bytes=10000,
        max_repository_files=100,
    )


def _make_repo(tmp_path: Path) -> tuple[Settings, Path]:
    config = _settings(tmp_path)
    root = Path(config.repository_root) / "octo" / "repo"
    root.mkdir(parents=True)
    return config, root


def test_graph_resolves_absolute_and_from_imports(tmp_path: Path) -> None:
    config, root = _make_repo(tmp_path)
    package = root / "pkg"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "worker.py").write_text("class Worker: pass\n", encoding="utf-8")
    (package / "helpers.py").write_text("def help_job(): pass\n", encoding="utf-8")
    (root / "main.py").write_text(
        "import pkg.worker\nfrom pkg import helpers\nfrom pkg.worker import Worker\nimport requests\n",
        encoding="utf-8",
    )

    index = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="abc",
        settings=config,
    )

    assert index.dependency_graph["main.py"] == [
        "pkg/__init__.py",
        "pkg/helpers.py",
        "pkg/worker.py",
    ]
    assert index.dependency_graph["pkg/worker.py"] == []
    assert "requests" not in str(index.dependency_graph)


def test_graph_resolves_relative_imports(tmp_path: Path) -> None:
    config, root = _make_repo(tmp_path)
    package = root / "pkg"
    subpackage = package / "sub"
    subpackage.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "common.py").write_text("VALUE = 1\n", encoding="utf-8")
    (subpackage / "__init__.py").write_text("", encoding="utf-8")
    (subpackage / "helpers.py").write_text("def run(): pass\n", encoding="utf-8")
    (subpackage / "service.py").write_text(
        "from . import helpers\nfrom .. import common\n",
        encoding="utf-8",
    )

    index = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="abc",
        settings=config,
    )

    assert index.dependency_graph["pkg/sub/service.py"] == [
        "pkg/__init__.py",
        "pkg/common.py",
        "pkg/sub/__init__.py",
        "pkg/sub/helpers.py",
    ]


def test_unresolved_and_external_imports_are_ignored() -> None:
    structures = {
        "main.py": {
            "imports": [
                {"type": "import", "module": "requests", "name": None, "level": 0},
                {
                    "type": "from_import",
                    "module": "missing",
                    "name": "thing",
                    "level": 0,
                },
            ]
        }
    }

    graph = build_dependency_graph(structures)

    assert graph == {"main.py": []}


def test_graph_is_deterministic_and_edges_are_bounded() -> None:
    structures = {
        "main.py": {
            "imports": [
                {"type": "import", "module": "zeta", "name": None, "level": 0},
                {"type": "import", "module": "alpha", "name": None, "level": 0},
                {"type": "import", "module": "middle", "name": None, "level": 0},
            ]
        },
        "zeta.py": {"imports": []},
        "alpha.py": {"imports": []},
        "middle.py": {"imports": []},
    }

    graph = build_dependency_graph(structures, max_dependencies_per_file=2)

    assert graph["main.py"] == ["alpha.py", "middle.py"]
    assert list(graph) == ["alpha.py", "main.py", "middle.py", "zeta.py"]


def test_graph_rejects_invalid_bound() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        build_dependency_graph({}, max_dependencies_per_file=-1)

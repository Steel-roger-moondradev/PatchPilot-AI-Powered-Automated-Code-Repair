"""Offline tests for bounded dependency-aware retrieval."""

import pytest

from app.agents.retrieval import (
    RetrievalChunk,
    RetrievalIndex,
    retrieve_with_dependencies,
)


def make_chunk(path: str, content: str, start: int = 1) -> RetrievalChunk:
    import hashlib

    return RetrievalChunk(
        repository_id="octo/repo",
        commit_hash="commit-1",
        path=path,
        start_line=start,
        end_line=start + content.count("\n"),
        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        text=content,
    )


def make_index(graph: dict[str, list[str]] | None = None) -> RetrievalIndex:
    chunks = [
        make_chunk("app.py", "def entrypoint():\n    return worker()"),
        make_chunk("worker.py", "def worker():\n    return database()"),
        make_chunk("database.py", "def database():\n    return connection()"),
        make_chunk("unused.py", "def unused():\n    pass"),
    ]
    return RetrievalIndex(
        repository_id="octo/repo",
        commit_hash="commit-1",
        chunks=chunks,
        dependency_graph=graph
        or {
            "app.py": ["worker.py"],
            "worker.py": ["database.py"],
            "database.py": ["worker.py"],
            "unused.py": [],
        },
    )


def test_expands_direct_dependencies_by_default() -> None:
    index = make_index()

    results = retrieve_with_dependencies(index, "entrypoint")

    assert [item["path"] for item in results] == ["app.py", "worker.py"]
    assert all(item["repository_id"] == "octo/repo" for item in results)
    assert all(item["commit_hash"] == "commit-1" for item in results)


def test_dependency_depth_controls_transitive_expansion() -> None:
    index = make_index()

    results = retrieve_with_dependencies(index, "entrypoint", dependency_depth=2)

    assert [item["path"] for item in results] == [
        "app.py",
        "worker.py",
        "database.py",
    ]


def test_zero_depth_returns_only_initial_retrieval() -> None:
    index = make_index()

    results = retrieve_with_dependencies(index, "entrypoint", dependency_depth=0)

    assert [item["path"] for item in results] == ["app.py"]


def test_dependency_cycles_do_not_duplicate_files() -> None:
    index = make_index(
        {
            "app.py": ["worker.py"],
            "worker.py": ["app.py", "database.py"],
            "database.py": ["worker.py"],
            "unused.py": [],
        }
    )

    results = retrieve_with_dependencies(index, "entrypoint", dependency_depth=5)

    assert [item["path"] for item in results] == [
        "app.py",
        "worker.py",
        "database.py",
    ]


def test_dependency_file_limit_is_enforced() -> None:
    index = make_index(
        {
            "app.py": ["worker.py", "database.py", "unused.py"],
            "worker.py": [],
            "database.py": [],
            "unused.py": [],
        }
    )

    results = retrieve_with_dependencies(
        index,
        "entrypoint",
        max_dependency_files=1,
    )

    assert [item["path"] for item in results] == ["app.py", "database.py"]


def test_context_budget_includes_initial_and_dependency_chunks() -> None:
    index = make_index()
    initial_size = len("def entrypoint():\n    return worker()")
    dependency_size = len("def worker():\n    return database()")

    results = retrieve_with_dependencies(
        index,
        "entrypoint",
        max_context_chars=initial_size + dependency_size - 1,
    )

    assert [item["path"] for item in results] == ["app.py"]


def test_unindexed_graph_targets_are_ignored() -> None:
    index = make_index({"app.py": ["../outside.py", "not-indexed.py", "worker.py"]})

    results = retrieve_with_dependencies(index, "entrypoint")

    assert [item["path"] for item in results] == ["app.py", "worker.py"]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"dependency_depth": -1}, "dependency_depth"),
        ({"max_dependency_files": -1}, "max_dependency_files"),
        ({"max_chunks_per_dependency": 0}, "max_chunks_per_dependency"),
    ],
)
def test_invalid_expansion_limits_are_rejected(kwargs: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        retrieve_with_dependencies(make_index(), "entrypoint", **kwargs)

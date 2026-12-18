"""Repository exploration using AST indexing and bounded retrieval."""

from __future__ import annotations

import asyncio
import hashlib
import re
from pathlib import Path, PurePosixPath
from typing import Any

from app.agents.retrieval import (
    ChromaVectorStore,
    SentenceTransformerEmbeddingProvider,
    build_index,
    retrieve_with_dependencies,
)
from app.agents.state import PatchPilotState
from app.config import Settings, get_settings
from app.schemas.workflow import WorkflowStatus, transition_status
from app.tools.registry import ToolRegistry


MAX_DEPENDENCY_DEPTH = 1
MAX_DEPENDENCY_FILES = 5
MAX_CHUNKS_PER_DEPENDENCY = 2


async def repository_explorer_node(
    state: PatchPilotState,
    *,
    tool_registry: ToolRegistry,
    settings: Settings | None = None,
    max_keywords: int = 8,
    max_files: int | None = None,
) -> PatchPilotState:
    """Build an AST index and retrieve complete, dependency-aware files."""

    settings = settings or get_settings()
    max_files = settings.max_retrieved_files if max_files is None else max_files

    if max_files <= 0:
        return _failure(state, "invalid_retrieval_limit: max_files must be positive")

    analysis = state.get("analysis")

    if analysis is None:
        return _failure(state, "missing_analysis: analysis must be produced first")

    owner = state["owner"]
    repo = state["repo"]
    workflow_id = state.get("workflow_id", "unknown")

    repository_path = Path(owner) / repo

    tree_result = tool_registry.execute(
        "get_repository_tree",
        {"repository_path": repository_path},
        workflow_id=workflow_id,
    )

    if not tree_result.ok:
        return _failure(state, f"repository_tree_failed: {tree_result.error}")

    repository_tree = tree_result.result if isinstance(tree_result.result, list) else []

    queries = _build_search_queries(
        keywords=analysis.keywords,
        relevant_symbols=analysis.relevant_symbols,
        relevant_file_paths=analysis.relevant_file_paths,
        limit=max_keywords,
    )

    search_results: list[dict[str, Any]] = []

    for query in queries:
        result = tool_registry.execute(
            "search_repository_code",
            {
                "repository_path": repository_path,
                "query": query,
                "max_results": 20,
            },
            workflow_id=workflow_id,
        )

        if result.ok and isinstance(result.result, list):
            search_results.extend(
                item for item in result.result if isinstance(item, dict)
            )

    # Primary retrieval: hybrid search identifies relevant paths.
    # Each selected path is then read as one complete file.
    relevant_files = await _retrieve_indexed_files(
        owner=owner,
        repo=repo,
        queries=queries,
        settings=settings,
        max_files=max_files,
        tool_registry=tool_registry,
        repository_path=repository_path,
        workflow_id=workflow_id,
    )

    # Explicit analyst paths are stronger retrieval hints than filename-only
    # search queries. Read them directly through the validated repository tool.
    # The tool remains responsible for repository-boundary and file checks.
    explicit_files = _retrieve_explicit_files(
        relevant_file_paths=analysis.relevant_file_paths,
        repository_path=repository_path,
        tool_registry=tool_registry,
        workflow_id=workflow_id,
        max_files=max_files,
        max_context_chars=settings.max_context_chars,
    )

    # Explicit analyst paths are authoritative. When the analyst identifies
    # test files, keep those exact tests and retain ranked production files as
    # supporting context, but do not flood the patch prompt with unrelated tests.
    explicit_test_paths = {
        _normalized_path(item.get("path"))
        for item in explicit_files
        if _is_test_path(item.get("path"))
    }
    if explicit_test_paths:
        relevant_files = [
            item
            for item in relevant_files
            if not _is_test_path(item.get("path"))
            or _normalized_path(item.get("path")) in explicit_test_paths
        ]

    # Explicit paths take priority; ranked implementation files remain useful
    # supporting evidence and are still subject to the global retrieval limits.
    relevant_files = _merge_retrieved_files(
        explicit_files,
        relevant_files,
        max_files=max_files,
        max_context_chars=settings.max_context_chars,
    )

    # Compatibility fallback when indexed retrieval is unavailable.
    if not relevant_files:
        relevant_files = _retrieve_legacy_files(
            search_results=search_results,
            analysis=analysis,
            repository_path=repository_path,
            tool_registry=tool_registry,
            workflow_id=workflow_id,
            max_files=max_files,
            max_context_chars=settings.max_context_chars,
        )

    return {
        "repository_tree": repository_tree,
        "search_results": search_results,
        "relevant_files": relevant_files,
        "status": state.get("status", WorkflowStatus.RUNNING),
    }



def _normalized_path(path: Any) -> str:
    """Return a stable repository-relative path key."""
    if not isinstance(path, str):
        return ""
    return path.replace("\\\\", "/").casefold()


def _is_test_path(path: Any) -> bool:
    """Identify conventional Python test paths without inspecting file content."""
    if not isinstance(path, str):
        return False
    pure = PurePosixPath(path.replace("\\\\", "/"))
    return (
        "test" in pure.parts
        or pure.name.startswith("test_")
        or pure.name.endswith("_test.py")
    )


def _is_safe_explicit_python_path(path: str) -> bool:
    """Accept only canonical repository-relative Python paths."""
    if (
        not isinstance(path, str)
        or not path.strip()
        or "\x00" in path
        or "\\" in path
        or path.startswith("/")
        or re.match(r"^[A-Za-z]:", path)
    ):
        return False

    pure = PurePosixPath(path)
    if pure.is_absolute() or pure.suffix.lower() != ".py":
        return False
    if any(part in {"", ".", ".."} for part in path.split("/")):
        return False
    return pure.as_posix() == path


def _retrieve_explicit_files(
    *,
    relevant_file_paths: list[str],
    repository_path: Path,
    tool_registry: ToolRegistry,
    workflow_id: str,
    max_files: int,
    max_context_chars: int,
) -> list[dict[str, Any]]:
    """Read exact files named by the analyst using the repository tool."""
    if max_files <= 0:
        return []

    retrieved: list[dict[str, Any]] = []
    seen: set[str] = set()
    total_chars = 0

    for relative_path in relevant_file_paths or []:
        if not _is_safe_explicit_python_path(relative_path):
            continue

        normalized = relative_path.casefold()
        if normalized in seen:
            continue
        seen.add(normalized)

        result = tool_registry.execute(
            "read_repository_file",
            {
                "repository_path": repository_path,
                "relative_path": relative_path,
            },
            workflow_id=workflow_id,
        )
        if not result.ok or not isinstance(result.result, dict):
            continue

        file_result = result.result
        content = file_result.get("content")
        path = file_result.get("path")

        if not isinstance(content, str) or not isinstance(path, str):
            continue
        if not _is_safe_explicit_python_path(path):
            continue
        if total_chars + len(content) > max_context_chars:
            continue

        retrieved.append(
            {
                "path": path,
                "start_line": file_result.get("start_line", 1),
                "end_line": file_result.get("end_line", len(content.splitlines())),
                "content": content,
                "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            }
        )
        total_chars += len(content)
        if len(retrieved) >= max_files:
            break

    return retrieved


def _merge_retrieved_files(
    preferred: list[dict[str, Any]],
    additional: list[dict[str, Any]],
    *,
    max_files: int,
    max_context_chars: int,
) -> list[dict[str, Any]]:
    """Deduplicate retrieval results and enforce global file/context bounds."""
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    total_chars = 0

    for item in [*preferred, *additional]:
        path = item.get("path")
        content = item.get("content")
        if not isinstance(path, str) or not isinstance(content, str):
            continue

        normalized = path.replace("\\", "/").casefold()
        if normalized in seen:
            continue
        if len(merged) >= max_files:
            break
        if total_chars + len(content) > max_context_chars:
            continue

        seen.add(normalized)
        merged.append(item)
        total_chars += len(content)

    return merged


async def _retrieve_indexed_files(
    *,
    owner: str,
    repo: str,
    queries: list[str],
    settings: Settings,
    max_files: int,
    tool_registry: ToolRegistry,
    repository_path: Path,
    workflow_id: str,
) -> list[dict[str, Any]]:
    """Retrieve ranked paths, then read each complete file exactly once."""

    if not queries or max_files <= 0:
        return []

    repository_root = Path(settings.repository_root).resolve()
    index_repository_path = (repository_root / owner / repo).resolve()

    # Prevent repository identifiers from escaping the configured root.
    try:
        index_repository_path.relative_to(repository_root)
    except ValueError:
        return []

    repository_id = f"{owner}/{repo}"

    try:
        embedding_provider = SentenceTransformerEmbeddingProvider(settings=settings)

        vector_store = ChromaVectorStore(
            settings.chroma_persist_directory,
            repository_id,
            embedding_model_name=settings.embedding_model_name,
        )

        index = await asyncio.to_thread(
            build_index,
            index_repository_path,
            repository_id=repository_id,
            settings=settings,
            embedding_provider=embedding_provider,
            vector_store=vector_store,
        )
    except Exception:
        # Keep the existing legacy retrieval fallback.
        return []

    if not index.chunks:
        return []

    ranked_paths: list[str] = []
    path_metadata: dict[str, dict[str, Any]] = {}
    seen_paths: set[str] = set()

    # Retrieve chunks to identify and rank relevant files.
    for query in queries:
        try:
            results = await asyncio.to_thread(
                retrieve_with_dependencies,
                index,
                query,
                embedding_provider=embedding_provider,
                limit=settings.max_retrieval_candidates,
                max_context_chars=settings.max_context_chars,
                dependency_depth=MAX_DEPENDENCY_DEPTH,
                max_dependency_files=MAX_DEPENDENCY_FILES,
                max_chunks_per_dependency=MAX_CHUNKS_PER_DEPENDENCY,
            )
        except Exception:
            continue

        for item in results:
            if not isinstance(item, dict):
                continue

            path = item.get("path")

            if not isinstance(path, str) or not path.strip():
                continue

            normalized_path = path.replace("\\", "/").casefold()

            metadata = path_metadata.setdefault(
                normalized_path,
                {
                    "repository_id": item.get("repository_id", repository_id),
                    "commit_hash": item.get("commit_hash"),
                },
            )
            # A file can be returned for several issue-analysis queries. Keep
            # the strongest observed normalized score for each component.
            for score_key in ("keyword_score", "semantic_score", "relevance_score"):
                score = item.get(score_key)
                if isinstance(score, (int, float)):
                    metadata[score_key] = max(
                        float(metadata.get(score_key, 0.0)), float(score)
                    )

            if normalized_path in seen_paths:
                continue

            seen_paths.add(normalized_path)
            ranked_paths.append(path)
            if len(ranked_paths) >= max_files:
                break

        if len(ranked_paths) >= max_files:
            break

    # Read complete files through the existing validated repository tool.
    complete_files: list[dict[str, Any]] = []
    total_chars = 0

    for relative_path in ranked_paths:
        result = tool_registry.execute(
            "read_repository_file",
            {
                "repository_path": repository_path,
                "relative_path": relative_path,
            },
            workflow_id=workflow_id,
        )

        if not result.ok or not isinstance(result.result, dict):
            continue

        file_result = result.result
        content = file_result.get("content")
        path = file_result.get("path")

        if not isinstance(content, str) or not isinstance(path, str):
            continue

        if total_chars + len(content) > settings.max_context_chars:
            continue

        normalized_path = path.replace("\\", "/").casefold()
        metadata = path_metadata.get(normalized_path, {})

        complete_files.append(
            {
                "path": path,
                "start_line": file_result.get("start_line", 1),
                "end_line": file_result.get("end_line", len(content.splitlines())),
                "content": content,
                "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
                "repository_id": metadata.get("repository_id", repository_id),
                "commit_hash": metadata.get("commit_hash"),
                **{
                    key: metadata[key]
                    for key in ("keyword_score", "semantic_score", "relevance_score")
                    if key in metadata
                },
            }
        )

        total_chars += len(content)

    return complete_files


def _retrieve_legacy_files(
    *,
    search_results: list[dict[str, Any]],
    analysis: Any,
    repository_path: Path,
    tool_registry: ToolRegistry,
    workflow_id: str,
    max_files: int,
    max_context_chars: int,
) -> list[dict[str, Any]]:
    """Use the original keyword-search workflow as a fallback."""

    if max_files <= 0:
        return []

    ranked_paths = _rank_paths(
        search_results,
        keywords=analysis.keywords,
        relevant_file_paths=analysis.relevant_file_paths,
        relevant_symbols=analysis.relevant_symbols,
    )[:max_files]

    relevant_files: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    total_chars = 0

    for path in ranked_paths:
        result = tool_registry.execute(
            "read_repository_file",
            {
                "repository_path": repository_path,
                "relative_path": path,
            },
            workflow_id=workflow_id,
        )

        if not result.ok or not isinstance(result.result, dict):
            continue

        file_result = result.result
        content = file_result.get("content")
        file_path = file_result.get("path")

        if not isinstance(content, str) or not isinstance(file_path, str):
            continue

        normalized_path = file_path.replace("\\", "/").casefold()

        if normalized_path in seen_paths:
            continue

        if total_chars + len(content) > max_context_chars:
            continue

        relevant_files.append(
            {
                "path": file_path,
                "start_line": file_result.get("start_line", 1),
                "end_line": file_result.get("end_line", len(content.splitlines())),
                "content": content,
                "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            }
        )

        seen_paths.add(normalized_path)
        total_chars += len(content)

    return relevant_files


def _build_search_queries(
    *,
    keywords: list[str],
    relevant_symbols: list[str],
    relevant_file_paths: list[str],
    limit: int,
) -> list[str]:
    """Build deduplicated search queries from analysis hints."""

    if limit <= 0:
        return []

    candidates: list[str] = []
    candidates.extend(keywords)
    candidates.extend(relevant_symbols)

    for file_path in relevant_file_paths:
        if not isinstance(file_path, str) or not file_path.strip():
            continue

        filename = Path(file_path.replace("\\", "/")).stem

        if filename:
            candidates.append(filename)

    queries: list[str] = []
    seen: set[str] = set()

    for candidate in candidates:
        if not isinstance(candidate, str):
            continue

        query = candidate.strip()
        normalized = query.casefold()

        if not query or normalized in seen:
            continue

        seen.add(normalized)
        queries.append(query)

        if len(queries) >= limit:
            break

    return queries


def _rank_paths(
    results: list[dict[str, Any]],
    keywords: list[str],
    relevant_file_paths: list[str] | None = None,
    relevant_symbols: list[str] | None = None,
) -> list[str]:
    """Rank files using content matches and analyst-provided hints."""

    scores: dict[str, int] = {}

    normalized_paths = {
        path.replace("\\", "/").casefold()
        for path in (relevant_file_paths or [])
        if isinstance(path, str)
    }

    normalized_symbols = [
        symbol.casefold()
        for symbol in (relevant_symbols or [])
        if isinstance(symbol, str) and symbol.strip()
    ]

    normalized_keywords = [
        keyword.casefold()
        for keyword in keywords
        if isinstance(keyword, str) and keyword.strip()
    ]

    for result in results:
        path = result.get("path")
        content = result.get("content", "")

        if not isinstance(path, str):
            continue

        normalized_path = path.replace("\\", "/").casefold()
        normalized_content = content.casefold() if isinstance(content, str) else ""

        score = scores.get(path, 0) + 1

        if normalized_path in normalized_paths:
            score += 10

        score += sum(
            1
            for keyword in normalized_keywords
            if keyword in normalized_path or keyword in normalized_content
        )

        score += sum(
            3
            for symbol in normalized_symbols
            if symbol in normalized_path or symbol in normalized_content
        )

        scores[path] = score

    return [
        path
        for path, _score in sorted(
            scores.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ]


def _failure(state: PatchPilotState, error: str) -> PatchPilotState:
    """Return a failed workflow state."""

    current_status = state.get("status", WorkflowStatus.RUNNING)

    return {
        "status": (
            current_status
            if current_status == WorkflowStatus.FAILED
            else transition_status(current_status, WorkflowStatus.FAILED)
        ),
        "errors": [error],
    }

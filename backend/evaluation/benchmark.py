"""Reproducible retrieval benchmark for PatchPilot.

Run from the project root:
    python -m evaluation.benchmark

Repositories in retrieval_dataset.json must already be cloned under
Settings.repository_root using the owner/repository directory structure.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path, PurePosixPath
from typing import Any

from app.agents.retrieval import (
    SentenceTransformerEmbeddingProvider,
    build_index,
    retrieve_hybrid,
    retrieve_semantic,
)
from app.config import get_settings
from evaluation.metrics import (
    mean_reciprocal_rank,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)


STRATEGIES = ("keyword", "semantic", "hybrid")
DEFAULT_K = 5
RETRIEVAL_CANDIDATES = 100


def _load_dataset(path: Path) -> list[dict[str, Any]]:
    """Load and validate the manually labelled retrieval dataset."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not load evaluation dataset: {path}") from exc

    if not isinstance(raw, list) or not raw:
        raise ValueError("Evaluation dataset must be a non-empty JSON array")

    validated: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for position, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Dataset entry {position} must be an object")

        issue_id = item.get("issue_id")
        query = item.get("query")
        repository = item.get("repository")
        relevant_files = item.get("relevant_files")

        if not isinstance(issue_id, str) or not issue_id.strip():
            raise ValueError(f"Dataset entry {position} has an invalid issue_id")
        if issue_id in seen_ids:
            raise ValueError(f"Duplicate issue_id: {issue_id}")
        seen_ids.add(issue_id)

        if not isinstance(query, str) or not query.strip():
            raise ValueError(f"{issue_id}: query must be a non-empty string")
        if not isinstance(repository, str) or not repository.strip():
            raise ValueError(f"{issue_id}: repository must be owner/repository")
        if not isinstance(relevant_files, list) or not relevant_files:
            raise ValueError(f"{issue_id}: relevant_files must be a non-empty list")
        if any(
            not isinstance(path, str) or not path.strip() for path in relevant_files
        ):
            raise ValueError(
                f"{issue_id}: every relevant file must be a non-empty path"
            )

        normalized_files = sorted(
            {
                _normalize_repository_file(path, issue_id=issue_id)
                for path in relevant_files
            }
        )
        validated.append(
            {
                "issue_id": issue_id,
                "query": query.strip(),
                "repository": repository.strip(),
                "relevant_files": normalized_files,
            }
        )

    return validated


def _normalize_repository_file(path: str, *, issue_id: str) -> str:
    """Reject absolute/traversal labels and normalize separators."""
    normalized = path.replace("\\", "/").strip()
    pure_path = PurePosixPath(normalized)
    if (
        not normalized
        or pure_path.is_absolute()
        or ".." in pure_path.parts
        or not pure_path.parts
    ):
        raise ValueError(f"{issue_id}: unsafe relevant file path: {path!r}")
    return pure_path.as_posix()


def _repository_path(repository_root: Path, repository: str) -> Path:
    """Resolve owner/repository beneath the configured repository root."""
    parts = repository.replace("\\", "/").split("/")
    if len(parts) != 2 or any(part in {"", ".", ".."} for part in parts):
        raise ValueError(
            f"Invalid repository {repository!r}; expected exactly 'owner/repository'"
        )

    root = repository_root.resolve()
    resolved = (root / parts[0] / parts[1]).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(
            f"Repository path escapes configured root: {repository}"
        ) from exc

    if not resolved.is_dir():
        raise FileNotFoundError(
            f"Repository {repository!r} was not found at {resolved}. "
            "Clone it beneath Settings.repository_root first."
        )
    return resolved


def _unique_file_paths(results: list[dict[str, Any]], *, k: int) -> list[str]:
    """Convert ranked chunks to ranked, unique repository file paths."""
    paths: list[str] = []
    seen: set[str] = set()
    for result in results:
        path = result.get("path")
        if isinstance(path, str) and path and path not in seen:
            seen.add(path)
            paths.append(path)
            if len(paths) >= k:
                break
    return paths


def _retrieve_for_strategy(
    strategy: str,
    *,
    index: Any,
    query: str,
    embedding_provider: SentenceTransformerEmbeddingProvider,
    max_context_chars: int,
) -> list[dict[str, Any]]:
    """Run one retrieval strategy using the production retrieval functions."""
    if strategy == "keyword":
        # Lexical-only BM25: no query embedding is supplied.
        return retrieve_hybrid(
            index,
            query,
            embedding_provider=None,
            limit=RETRIEVAL_CANDIDATES,
            candidate_limit=RETRIEVAL_CANDIDATES,
            lexical_weight=1.0,
            semantic_weight=0.0,
            max_context_chars=max_context_chars,
        )

    if strategy == "semantic":
        return retrieve_semantic(
            index,
            query,
            embedding_provider=embedding_provider,
            limit=RETRIEVAL_CANDIDATES,
            max_context_chars=max_context_chars,
        )

    if strategy == "hybrid":
        return retrieve_hybrid(
            index,
            query,
            embedding_provider=embedding_provider,
            limit=RETRIEVAL_CANDIDATES,
            candidate_limit=RETRIEVAL_CANDIDATES,
            lexical_weight=0.4,
            semantic_weight=0.6,
            max_context_chars=max_context_chars,
        )

    raise ValueError(f"Unsupported retrieval strategy: {strategy}")


def _aggregate(
    issue_results: list[dict[str, Any]],
    *,
    strategy: str,
) -> dict[str, float]:
    """Calculate macro-averaged metrics across all evaluation issues."""
    rows = [item["strategies"][strategy] for item in issue_results]
    if not rows:
        return {
            "precision_at_5": 0.0,
            "recall_at_5": 0.0,
            "mrr": 0.0,
            "average_latency_ms": 0.0,
        }

    return {
        "precision_at_5": statistics.fmean(row["precision_at_5"] for row in rows),
        "recall_at_5": statistics.fmean(row["recall_at_5"] for row in rows),
        "mrr": mean_reciprocal_rank(
            [
                (row["retrieved_files"], item["relevant_files"])
                for item in issue_results
                for row in [item["strategies"][strategy]]
            ]
        ),
        "average_latency_ms": statistics.fmean(row["latency_ms"] for row in rows),
    }


def run_benchmark(
    *,
    dataset_path: Path,
    output_dir: Path,
    k: int = DEFAULT_K,
) -> dict[str, Any]:
    """Run keyword, semantic, and hybrid retrieval for every dataset issue."""
    if k <= 0:
        raise ValueError("k must be greater than zero")

    settings = get_settings()
    dataset = _load_dataset(dataset_path)
    repository_root = Path(settings.repository_root)
    embedding_provider = SentenceTransformerEmbeddingProvider(settings=settings)

    # Build each repository index once, then reuse it for all its queries.
    indexes: dict[str, Any] = {}
    issue_results: list[dict[str, Any]] = []

    for item in dataset:
        repository = item["repository"]
        if repository not in indexes:
            local_path = _repository_path(repository_root, repository)
            indexes[repository] = build_index(
                local_path,
                repository_id=repository,
                settings=settings,
                embedding_provider=embedding_provider,
                # Evaluation uses an in-memory index. It does not write to the
                # production Chroma collection or alter application data.
                vector_store=None,
            )

        index = indexes[repository]
        strategy_results: dict[str, Any] = {}
        for strategy in STRATEGIES:
            started = time.perf_counter()
            chunks = _retrieve_for_strategy(
                strategy,
                index=index,
                query=item["query"],
                embedding_provider=embedding_provider,
                max_context_chars=settings.max_context_chars,
            )
            latency_ms = (time.perf_counter() - started) * 1000
            retrieved_files = _unique_file_paths(chunks, k=k)
            relevant_files = item["relevant_files"]

            strategy_results[strategy] = {
                "retrieved_files": retrieved_files,
                "precision_at_5": precision_at_k(retrieved_files, relevant_files, k=k),
                "recall_at_5": recall_at_k(retrieved_files, relevant_files, k=k),
                "reciprocal_rank": reciprocal_rank(retrieved_files, relevant_files),
                "latency_ms": round(latency_ms, 3),
            }

        issue_result = {
            "issue_id": item["issue_id"],
            "repository": repository,
            "query": item["query"],
            "relevant_files": item["relevant_files"],
            "index_mode": index.mode,
            "indexed_chunks": len(index.chunks),
            "strategies": strategy_results,
        }
        issue_results.append(issue_result)

    aggregate = {
        strategy: _aggregate(issue_results, strategy=strategy)
        for strategy in STRATEGIES
    }

    report = {
        "dataset": str(dataset_path),
        "issue_count": len(dataset),
        "k": k,
        "repository_count": len(indexes),
        "strategies": aggregate,
        "issues": issue_results,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "benchmark_results.json"
    markdown_path = output_dir / "benchmark_report.md"

    json_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    markdown_path.write_text(_render_markdown_report(report), encoding="utf-8")

    print(f"Evaluated {len(dataset)} issues across {len(indexes)} repositories.")
    print(f"JSON results: {json_path}")
    print(f"Markdown report: {markdown_path}")
    print()
    print("| Strategy | Precision@5 | Recall@5 | MRR | Avg latency (ms) |")
    print("|---|---:|---:|---:|---:|")
    for strategy, values in aggregate.items():
        print(
            f"| {strategy} | {values['precision_at_5']:.4f} "
            f"| {values['recall_at_5']:.4f} | {values['mrr']:.4f} "
            f"| {values['average_latency_ms']:.2f} |"
        )

    return report


def _render_markdown_report(report: dict[str, Any]) -> str:
    """Render a compact, reproducible aggregate benchmark report."""
    lines = [
        "# PatchPilot Retrieval Benchmark",
        "",
        f"- Evaluation issues: {report['issue_count']}",
        f"- Repositories: {report['repository_count']}",
        f"- K: {report['k']}",
        "",
        "| Strategy | Precision@5 | Recall@5 | MRR | Avg latency (ms) |",
        "|---|---:|---:|---:|---:|",
    ]

    for strategy, values in report["strategies"].items():
        lines.append(
            f"| {strategy} | {values['precision_at_5']:.4f} "
            f"| {values['recall_at_5']:.4f} | {values['mrr']:.4f} "
            f"| {values['average_latency_ms']:.2f} |"
        )

    lines.extend(["", "## Per-issue results", ""])
    for issue in report["issues"]:
        lines.extend(
            [
                f"### {issue['issue_id']} — {issue['repository']}",
                "",
                f"Query: {issue['query']}",
                "",
                f"Relevant files: {', '.join(issue['relevant_files'])}",
                "",
            ]
        )
        for strategy in STRATEGIES:
            result = issue["strategies"][strategy]
            lines.append(
                f"- **{strategy}:** P@5={result['precision_at_5']:.4f}, "
                f"R@5={result['recall_at_5']:.4f}, "
                f"RR={result['reciprocal_rank']:.4f}, "
                f"latency={result['latency_ms']:.2f} ms"
            )
            lines.append(
                f"  Retrieved: {', '.join(result['retrieved_files']) or '(none)'}"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    default_dataset = Path(__file__).with_name("retrieval_dataset.json")
    default_output = Path(__file__).with_name("results")
    parser.add_argument("--dataset", type=Path, default=default_dataset)
    parser.add_argument("--output-dir", type=Path, default=default_output)
    parser.add_argument("--k", type=int, default=DEFAULT_K)
    args = parser.parse_args()

    run_benchmark(
        dataset_path=args.dataset,
        output_dir=args.output_dir,
        k=args.k,
    )


if __name__ == "__main__":
    main()

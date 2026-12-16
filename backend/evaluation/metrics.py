from typing import Sequence


def precision_at_k(
    retrieved_files: Sequence[str],
    relevant_files: Sequence[str],
    k: int = 5,
) -> float:
    """Calculate the fraction of top-k retrieved files that are relevant."""
    if k <= 0:
        raise ValueError("k must be greater than zero")

    retrieved = retrieved_files[:k]
    if not retrieved:
        return 0.0

    relevant = set(relevant_files)
    return len(set(retrieved) & relevant) / k


def recall_at_k(
    retrieved_files: Sequence[str],
    relevant_files: Sequence[str],
    k: int = 5,
) -> float:
    """Calculate the fraction of relevant files found in top-k results."""
    if k <= 0:
        raise ValueError("k must be greater than zero")

    relevant = set(relevant_files)
    if not relevant:
        return 0.0

    retrieved = set(retrieved_files[:k])
    return len(retrieved & relevant) / len(relevant)


def reciprocal_rank(
    retrieved_files: Sequence[str],
    relevant_files: Sequence[str],
) -> float:
    """Return reciprocal rank of the first relevant retrieved file."""
    relevant = set(relevant_files)

    for rank, file_path in enumerate(retrieved_files, start=1):
        if file_path in relevant:
            return 1.0 / rank

    return 0.0


def mean_reciprocal_rank(
    results: Sequence[tuple[Sequence[str], Sequence[str]]],
) -> float:
    """Calculate MRR across multiple queries."""
    if not results:
        return 0.0

    scores = [reciprocal_rank(retrieved, relevant) for retrieved, relevant in results]

    return sum(scores) / len(scores)


def success_rate(successes: int, total: int) -> float:
    """Return a bounded success rate; empty samples are reported as zero."""
    if successes < 0 or total < 0 or successes > total:
        raise ValueError("successes and total must satisfy 0 <= successes <= total")
    if total == 0:
        return 0.0
    return successes / total

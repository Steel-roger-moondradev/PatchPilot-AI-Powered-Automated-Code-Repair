"""Focused tests for BM25 and weighted hybrid retrieval."""

from pathlib import Path

import pytest

from app.agents.retrieval import build_index, retrieve_hybrid
from app.config import Settings


def make_repo(tmp_path: Path) -> tuple[Settings, Path]:
    config = Settings(
        repository_root=str(tmp_path / "repositories"),
        max_file_bytes=10000,
        max_repository_files=100,
    )
    root = Path(config.repository_root) / "octo" / "repo"
    root.mkdir(parents=True)
    return config, root


def test_hybrid_bm25_retrieves_partial_lexical_matches(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    (root / "auth.py").write_text(
        "def verify_access_token(token):\n    return validate_token(token)\n",
        encoding="utf-8",
    )
    (root / "billing.py").write_text(
        "def calculate_invoice_total(items):\n    return sum(items)\n",
        encoding="utf-8",
    )
    index = build_index(
        root, repository_id="octo/repo", commit_hash="commit", settings=config
    )

    results = retrieve_hybrid(
        index, "validate access token", limit=2, max_context_chars=1000
    )

    assert results
    assert results[0]["path"] == "auth.py"
    assert 0.0 <= results[0]["keyword_score"] <= 1.0
    assert 0.0 <= results[0]["relevance_score"] <= 1.0
    assert "semantic_score" not in results[0]


def test_hybrid_weighted_fusion_combines_lexical_and_semantic_scores(
    tmp_path: Path,
) -> None:
    config, root = make_repo(tmp_path)
    (root / "lexical.py").write_text(
        "def resolve_session_token():\n    return True\n", encoding="utf-8"
    )
    (root / "semantic.py").write_text(
        "def authenticate_identity():\n    return True\n", encoding="utf-8"
    )

    class Provider:
        def embed(self, texts):
            return [
                [1.0, 0.0] if "authenticate" in text else [0.0, 1.0] for text in texts
            ]

        def embed_query(self, text):
            return [1.0, 0.0]

    provider = Provider()
    index = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="commit",
        settings=config,
        embedding_provider=provider,
    )
    results = retrieve_hybrid(
        index,
        "resolve session token",
        embedding_provider=provider,
        limit=2,
        max_context_chars=1000,
        lexical_weight=0.8,
        semantic_weight=0.2,
    )

    assert [item["path"] for item in results] == ["lexical.py", "semantic.py"]
    assert all(0.0 <= item["keyword_score"] <= 1.0 for item in results)
    assert all(0.0 <= item["semantic_score"] <= 1.0 for item in results)
    assert all(0.0 <= item["relevance_score"] <= 1.0 for item in results)


def test_hybrid_validates_weights_and_candidate_limit(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    (root / "main.py").write_text("def run():\n    return True\n", encoding="utf-8")
    index = build_index(
        root, repository_id="octo/repo", commit_hash="commit", settings=config
    )

    with pytest.raises(ValueError, match="weight"):
        retrieve_hybrid(index, "run", lexical_weight=0, semantic_weight=0)
    with pytest.raises(ValueError, match="candidate_limit"):
        retrieve_hybrid(index, "run", candidate_limit=0)


def test_hybrid_preserves_provenance_and_context_budget(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    (root / "main.py").write_text(
        "def authenticate_user():\n    return validate_credentials()\n",
        encoding="utf-8",
    )
    index = build_index(
        root, repository_id="octo/repo", commit_hash="commit-123", settings=config
    )

    results = retrieve_hybrid(
        index, "authenticate credentials", limit=5, max_context_chars=100
    )

    assert results
    assert all(item["repository_id"] == "octo/repo" for item in results)
    assert all(item["commit_hash"] == "commit-123" for item in results)
    assert all(item["content_hash"] for item in results)
    assert sum(len(item["content"]) for item in results) <= 100

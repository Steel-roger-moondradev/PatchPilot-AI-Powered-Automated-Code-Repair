import shutil
from pathlib import Path

from app.config import get_settings
from app.agents.retrieval import (
    SentenceTransformerEmbeddingProvider,
    ChromaVectorStore,
    build_index,
    retrieve_with_dependencies,
)

settings = get_settings()
repository_root = Path(settings.repository_root)
repository_root.mkdir(parents=True, exist_ok=True)

repo_path = repository_root / "_phase4_smoke"
shutil.rmtree(repo_path, ignore_errors=True)
repo_path.mkdir(parents=True)

try:
    source = """def authenticate_user(username: str, password: str) -> bool:
    return verify_token(username, password)


def verify_token(username: str, token: str) -> bool:
    return bool(username and token)
"""

    (repo_path / "auth.py").write_text(source, encoding="utf-8")

    repository_id = "phase4-smoke/auth-test"
    commit_hash = "phase4-smoke-commit"

    provider = SentenceTransformerEmbeddingProvider(settings=settings)

    vector_store = ChromaVectorStore(
        settings.chroma_persist_directory,
        repository_id,
        embedding_model_name=settings.embedding_model_name,
    )

    index = build_index(
        repo_path,
        repository_id=repository_id,
        commit_hash=commit_hash,
        settings=settings,
        embedding_provider=provider,
        vector_store=vector_store,
    )

    print("\n--- INDEX RESULTS ---")
    print("Indexed chunks:", len(index.chunks))

    for chunk in index.chunks:
        print(
            chunk.path,
            chunk.start_line,
            chunk.end_line,
            "Empty:",
            not bool(chunk.text.strip()),
            "Hash:",
            chunk.content_hash,
            "Commit:",
            chunk.commit_hash,
        )

    assert index.chunks, "Index is empty"
    assert all(chunk.text.strip() for chunk in index.chunks)
    assert all(chunk.commit_hash == commit_hash for chunk in index.chunks)

    query = "authentication token validation user credentials"

    results = retrieve_with_dependencies(
        index,
        query,
        embedding_provider=provider,
        limit=5,
        max_context_chars=10000,
        dependency_depth=0,
    )

    print("\n--- SEMANTIC RETRIEVAL RESULTS ---")
    print("Retrieved chunks:", len(results))

    for item in results:
        print(
            item["path"],
            item["start_line"],
            item["end_line"],
            "Content:",
            repr(item["content"]),
            "Hash:",
            item["content_hash"],
            "Commit:",
            item["commit_hash"],
        )

    assert results, "Semantic retrieval returned no results"
    assert all(item["content"].strip() for item in results)
    assert all(item["content_hash"] for item in results)
    assert all(item["commit_hash"] == commit_hash for item in results)

    print("\n--- CHROMA PERSISTENCE CHECK ---")

    query_vector = provider.embed_query(query)

    reopened_store = ChromaVectorStore(
        settings.chroma_persist_directory,
        repository_id,
        embedding_model_name=settings.embedding_model_name,
    )

    persisted_ids = reopened_store.query(
        query_vector,
        commit_hash=commit_hash,
        limit=5,
    )

    print("Persisted vector results:", len(persisted_ids))
    assert persisted_ids, "ChromaDB persistence verification failed"

    print("\nPHASE 4.2 SMOKE TEST PASSED")

finally:
    shutil.rmtree(repo_path, ignore_errors=True)

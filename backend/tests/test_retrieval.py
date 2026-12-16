"""Offline tests for bounded repository retrieval and AST indexing."""

import hashlib
from pathlib import Path


from app.agents.retrieval import (
    SentenceTransformerEmbeddingProvider,
    build_index,
    chunk_source,
    retrieve_hybrid,
    retrieve_semantic,
    _select_bounded_chunks,
)
from app.config import Settings


def settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "repository_root": str(tmp_path / "repositories"),
        "max_file_bytes": 10000,
        "max_repository_files": 100,
    }
    values.update(overrides)
    return Settings(**values)


def make_repo(
    tmp_path: Path, owner: str = "octo", repo: str = "repo"
) -> tuple[Settings, Path]:
    config = settings(tmp_path)
    root = Path(config.repository_root) / owner / repo
    root.mkdir(parents=True)
    return config, root


def test_empty_repository_builds_empty_index(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)

    index = build_index(
        root, repository_id="octo/repo", commit_hash="commit", settings=config
    )

    assert index.chunks == []
    assert index.mode == "exact"


def test_chunk_boundaries_overlap_and_provenance() -> None:
    chunks = chunk_source(
        "\n".join(f"line-{number}" for number in range(1, 7)),
        repository_id="octo/repo",
        commit_hash="abc",
        path="src/main.py",
        chunk_lines=3,
        overlap_lines=1,
    )

    assert [(chunk.start_line, chunk.end_line) for chunk in chunks] == [
        (1, 3),
        (3, 5),
        (5, 6),
    ]
    assert chunks[0].repository_id == "octo/repo"
    assert chunks[1].content_hash


def test_exact_retrieval_is_stable_and_source_grounded(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    (root / "b.py").write_text("target\n", encoding="utf-8")
    (root / "a.py").write_text("target\n", encoding="utf-8")
    index = build_index(
        root, repository_id="octo/repo", commit_hash="commit", settings=config
    )

    results = retrieve_semantic(index, "target", limit=5, max_context_chars=100)

    assert [result["path"] for result in results] == ["a.py", "b.py"]
    assert all(result["repository_id"] == "octo/repo" for result in results)
    assert all(result["commit_hash"] == "commit" for result in results)


def test_context_budget_and_duplicate_results_are_bounded(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    (root / "main.py").write_text("needle\n" * 5, encoding="utf-8")
    index = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="commit",
        settings=config,
        chunk_lines=2,
        overlap_lines=1,
    )
    duplicate = index.chunks[0]
    index.chunks.append(duplicate)

    results = retrieve_hybrid(index, "needle", limit=10, max_context_chars=15)

    assert len(results) == 1
    assert len(results[0]["content"]) <= 15


def test_repositories_are_isolated(tmp_path: Path) -> None:
    config, first = make_repo(tmp_path, "one", "repo")
    second = Path(config.repository_root) / "two" / "repo"
    second.mkdir(parents=True)
    (first / "main.py").write_text("first-only\n", encoding="utf-8")
    (second / "main.py").write_text("second-only\n", encoding="utf-8")
    first_index = build_index(
        first, repository_id="one/repo", commit_hash="one", settings=config
    )
    second_index = build_index(
        second, repository_id="two/repo", commit_hash="two", settings=config
    )

    assert (
        retrieve_semantic(first_index, "second-only", limit=5, max_context_chars=100)
        == []
    )
    assert (
        retrieve_semantic(second_index, "second-only", limit=5, max_context_chars=100)[
            0
        ]["repository_id"]
        == "two/repo"
    )


def test_embedding_failure_falls_back_to_exact_search(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    (root / "main.py").write_text("fallback-term\n", encoding="utf-8")

    class BrokenProvider:
        def embed(self, texts):
            raise RuntimeError("embedding unavailable")

        def embed_query(self, text):
            raise RuntimeError("embedding unavailable")

    index = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="commit",
        settings=config,
        embedding_provider=BrokenProvider(),
    )

    assert index.mode == "exact_fallback"
    assert (
        retrieve_semantic(
            index,
            "fallback-term",
            embedding_provider=BrokenProvider(),
            max_context_chars=100,
        )[0]["path"]
        == "main.py"
    )


def test_semantic_results_are_ranked_and_hybrid_deduplicates(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    (root / "main.py").write_text("exact-term semantic\n", encoding="utf-8")
    (root / "other.py").write_text("semantic-only\n", encoding="utf-8")

    class Provider:
        def embed(self, texts):
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

    index = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="commit",
        settings=config,
        embedding_provider=Provider(),
    )
    results = retrieve_hybrid(
        index,
        "exact-term",
        embedding_provider=Provider(),
        limit=5,
        max_context_chars=100,
    )

    assert index.mode == "semantic"
    assert [item["path"] for item in results] == ["main.py", "other.py"]


def test_oversized_files_are_not_indexed(tmp_path: Path) -> None:
    config = settings(tmp_path, max_file_bytes=5)
    root = Path(config.repository_root) / "octo" / "repo"
    root.mkdir(parents=True)
    (root / "large.py").write_text("too-large", encoding="utf-8")

    index = build_index(
        root, repository_id="octo/repo", commit_hash="commit", settings=config
    )

    assert index.chunks == []


def test_index_stores_ast_metadata_and_source_provenance(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    source = "class Worker:\n    def run(self):\n        process_job()\n"
    (root / "worker.py").write_text(source, encoding="utf-8")

    index = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="commit-123",
        settings=config,
    )

    structure = index.file_structures["worker.py"]

    assert structure["path"] == "worker.py"
    assert structure["repository_id"] == "octo/repo"
    assert structure["commit_hash"] == "commit-123"
    assert (
        structure["content_hash"] == hashlib.sha256(source.encode("utf-8")).hexdigest()
    )
    assert structure["parse_error"] is None
    assert any(
        symbol["name"] == "Worker" and symbol["type"] == "class"
        for symbol in structure["symbols"]
    )
    assert any(
        symbol["name"] == "run" and symbol["type"] == "method"
        for symbol in structure["symbols"]
    )
    assert any(call["name"] == "process_job" for call in structure["calls"])


def test_syntax_error_is_recorded_without_stopping_indexing(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    invalid_source = "def broken(:\n    pass\n"
    valid_source = "def healthy():\n    return True\n"
    (root / "broken.py").write_text(invalid_source, encoding="utf-8")
    (root / "healthy.py").write_text(valid_source, encoding="utf-8")

    index = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="commit",
        settings=config,
    )

    assert "broken.py" in index.file_structures
    assert index.file_structures["broken.py"]["parse_error"] is not None
    assert "healthy.py" in index.file_structures
    assert index.file_structures["healthy.py"]["parse_error"] is None
    assert any(chunk.path == "broken.py" for chunk in index.chunks)
    assert any(chunk.path == "healthy.py" for chunk in index.chunks)


def test_oversized_files_are_excluded_from_ast_metadata(tmp_path: Path) -> None:
    config = settings(tmp_path, max_file_bytes=5)
    root = Path(config.repository_root) / "octo" / "repo"
    root.mkdir(parents=True)
    (root / "large.py").write_text("too-large", encoding="utf-8")

    index = build_index(
        root, repository_id="octo/repo", commit_hash="commit", settings=config
    )

    assert "large.py" not in index.file_structures
    assert all(chunk.path != "large.py" for chunk in index.chunks)


def test_repository_file_limit_is_enforced_independently(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    for name in ("a.py", "b.py", "c.py"):
        (root / name).write_text(
            f"def {name[0]}():\\n    return True\\n", encoding="utf-8"
        )
    limited = Settings(
        repository_root=str(Path(config.repository_root)),
        max_file_bytes=10000,
        max_repository_files=2,
    )

    index = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="commit",
        settings=limited,
    )

    assert len(index.file_structures) == 2
    assert {chunk.path for chunk in index.chunks} == {"a.py", "b.py"}


def test_chunk_limit_is_enforced_per_file(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    # Invalid Python intentionally exercises bounded line-based fallback.
    source = "\n".join(f"needle_{line}" for line in range(1, 251))
    (root / "large.py").write_text(source, encoding="utf-8")
    limited = settings(tmp_path, max_chunks_per_file=2)

    index = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="commit",
        settings=limited,
        chunk_lines=20,
        overlap_lines=2,
    )

    file_chunks = [chunk for chunk in index.chunks if chunk.path == "large.py"]
    assert len(file_chunks) == 2
    assert [(chunk.start_line, chunk.end_line) for chunk in file_chunks] == [
        (1, 20),
        (235, 250),
    ]


def test_bounded_selection_preserves_ast_chunk_between_even_samples() -> None:
    from app.agents.retrieval import RetrievalChunk

    chunks = [
        RetrievalChunk(
            repository_id="octo/repo",
            commit_hash="commit",
            path="large.py",
            start_line=index * 10 + 1,
            end_line=(index + 1) * 10,
            content_hash=str(index),
            text=f"chunk-{index}",
        )
        for index in range(128)
    ]
    # Chunk 50 is between the old evenly distributed sample positions.
    symbols = [
        {
            "type": "function",
            "name": "relevant_function",
            "start_line": 501,
            "end_line": 510,
        }
    ]

    selected = _select_bounded_chunks(chunks, 20, symbols=symbols)

    assert len(selected) == 20
    assert chunks[50] in selected
    assert selected == _select_bounded_chunks(chunks, 20, symbols=symbols)


def test_bounded_selection_respects_limit_when_ast_anchors_exceed_budget() -> None:
    from app.agents.retrieval import RetrievalChunk

    chunks = [
        RetrievalChunk(
            repository_id="octo/repo",
            commit_hash="commit",
            path="large.py",
            start_line=index * 10 + 1,
            end_line=(index + 1) * 10,
            content_hash=str(index),
            text=f"chunk-{index}",
        )
        for index in range(30)
    ]
    symbols = [
        {
            "type": "function",
            "name": f"function_{index}",
            "start_line": index * 10 + 1,
            "end_line": index * 10 + 10,
        }
        for index in range(30)
    ]

    selected = _select_bounded_chunks(chunks, 5, symbols=symbols)

    assert len(selected) == 5
    assert selected == _select_bounded_chunks(chunks, 5, symbols=symbols)


class FakeVectorStore:
    def __init__(self):
        self.vectors = {}
        self.upserted = []
        self.queried = []

    def existing_embeddings(self, chunks):
        from app.agents.retrieval import _chunk_vector_id

        return {
            _chunk_vector_id(chunk): self.vectors[_chunk_vector_id(chunk)]
            for chunk in chunks
            if _chunk_vector_id(chunk) in self.vectors
        }

    def upsert(self, chunks):
        from app.agents.retrieval import _chunk_vector_id

        self.upserted = list(chunks)
        for chunk in chunks:
            self.vectors[_chunk_vector_id(chunk)] = list(chunk.embedding or [])

    def prune(self, chunks, *, commit_hash):
        return None

    def query(self, query_embedding, *, commit_hash, limit):
        from app.agents.retrieval import _chunk_vector_id

        self.queried.append((query_embedding, commit_hash, limit))
        return [_chunk_vector_id(chunk) for chunk in self.upserted[:limit]]


def test_persistent_vector_store_reuses_embeddings_for_unchanged_chunks(
    tmp_path: Path,
) -> None:
    config, root = make_repo(tmp_path)
    (root / "main.py").write_text("def process():\n    return True\n", encoding="utf-8")
    store = FakeVectorStore()

    class CountingProvider:
        def __init__(self):
            self.calls = []

        def embed(self, texts):
            self.calls.append(list(texts))
            return [[0.25, 0.75] for _ in texts]

        def embed_query(self, text):
            return [0.25, 0.75]

    provider = CountingProvider()
    first = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="commit",
        settings=config,
        embedding_provider=provider,
        vector_store=store,
    )
    second = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="commit",
        settings=config,
        embedding_provider=provider,
        vector_store=store,
    )

    assert first.mode == second.mode == "semantic"
    assert len(provider.calls) == 1
    assert len(provider.calls[0]) == len(first.chunks)
    assert all(chunk.embedding == (0.25, 0.75) for chunk in second.chunks)


def test_semantic_retrieval_uses_persistent_vector_store(tmp_path: Path) -> None:
    config, root = make_repo(tmp_path)
    (root / "main.py").write_text("def process():\n    return True\n", encoding="utf-8")
    store = FakeVectorStore()

    class Provider:
        def embed(self, texts):
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

    provider = Provider()
    index = build_index(
        root,
        repository_id="octo/repo",
        commit_hash="commit",
        settings=config,
        embedding_provider=provider,
        vector_store=store,
    )

    results = retrieve_semantic(
        index, "process", embedding_provider=provider, limit=2, max_context_chars=500
    )

    assert len(results) == 1
    assert store.queried == [([1.0, 0.0], "commit", 1)]


def test_sentence_transformer_provider_batches_and_normalizes(monkeypatch) -> None:
    class FakeModel:
        def __init__(self):
            self.calls = []

        def encode(self, texts, **kwargs):
            self.calls.append((texts, kwargs))
            return [[0.6, 0.8] for _ in texts]

    model = FakeModel()
    monkeypatch.setattr(
        "app.agents.retrieval._load_embedding_model",
        lambda model_name, device: model,
    )
    provider = SentenceTransformerEmbeddingProvider(
        model_name="test-model", batch_size=4, device="cpu"
    )

    vectors = provider.embed(["first chunk", "second chunk"])
    query_vector = provider.embed_query("search query")

    assert vectors == [[0.6, 0.8], [0.6, 0.8]]
    assert query_vector == [0.6, 0.8]
    assert model.calls[0][1]["batch_size"] == 4
    assert model.calls[0][1]["normalize_embeddings"] is True
    assert model.calls[0][1]["show_progress_bar"] is False

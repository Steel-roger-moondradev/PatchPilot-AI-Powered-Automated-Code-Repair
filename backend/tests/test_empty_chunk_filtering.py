from __future__ import annotations

import hashlib

from app.agents.retrieval import (
    ChromaVectorStore,
    RetrievalChunk,
    chunk_source,
)


def test_structural_chunking_skips_whitespace_only_gaps() -> None:
    source = " \n\ndef first():\n    return 1\n\n\ndef second():\n    return 2\n"
    symbols = [
        {"type": "function", "class_name": None, "start_line": 3, "end_line": 4},
        {"type": "function", "class_name": None, "start_line": 7, "end_line": 8},
    ]

    chunks = chunk_source(
        source,
        repository_id="owner/repo",
        commit_hash="commit-1",
        path="sample.py",
        symbols=symbols,
    )

    assert [chunk.text for chunk in chunks] == [
        "def first():\n    return 1",
        "def second():\n    return 2",
    ]
    assert [(chunk.start_line, chunk.end_line) for chunk in chunks] == [(3, 4), (7, 8)]
    assert all(chunk.text.strip() for chunk in chunks)
    assert all(
        chunk.content_hash == hashlib.sha256(chunk.text.encode("utf-8")).hexdigest()
        for chunk in chunks
    )


def test_line_chunking_skips_blank_windows() -> None:
    chunks = chunk_source(
        "def run():\n\n    return True\n\n",
        repository_id="owner/repo",
        commit_hash="commit-1",
        path="sample.py",
        chunk_lines=1,
        overlap_lines=0,
    )

    assert [chunk.text for chunk in chunks] == ["def run():", "    return True"]
    assert all(chunk.text.strip() for chunk in chunks)


def test_whitespace_only_file_produces_no_chunks() -> None:
    chunks = chunk_source(
        "\n  \n\t\n",
        repository_id="owner/repo",
        commit_hash="commit-1",
        path="empty.py",
    )

    assert chunks == []


def test_chroma_upsert_does_not_persist_whitespace_only_chunks() -> None:
    class CollectionSpy:
        called = False

        def upsert(self, **kwargs) -> None:
            self.called = True

    store = ChromaVectorStore.__new__(ChromaVectorStore)
    store.collection = CollectionSpy()
    blank_chunk = RetrievalChunk(
        repository_id="owner/repo",
        commit_hash="commit-1",
        path="sample.py",
        start_line=1,
        end_line=1,
        content_hash=hashlib.sha256(b" \n").hexdigest(),
        text=" \n",
    )

    store.upsert([blank_chunk])

    assert store.collection.called is False

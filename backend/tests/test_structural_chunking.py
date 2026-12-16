"""Tests for AST-aware structural repository chunking."""

from app.agents.retrieval import chunk_source


def test_structural_chunking_keeps_top_level_definitions_together() -> None:
    source = (
        "# module header\n"
        "class Worker:\n"
        "    def run(self):\n"
        "        process_job()\n"
        "        return True\n"
        "# separator\n"
        "def helper():\n"
        "    return 1\n"
        "# footer\n"
    )
    symbols = [
        {
            "name": "Worker",
            "qualified_name": "Worker",
            "type": "class",
            "class_name": None,
            "start_line": 2,
            "end_line": 5,
        },
        {
            "name": "run",
            "qualified_name": "Worker.run",
            "type": "method",
            "class_name": "Worker",
            "start_line": 3,
            "end_line": 5,
        },
        {
            "name": "helper",
            "qualified_name": "helper",
            "type": "function",
            "class_name": None,
            "start_line": 7,
            "end_line": 8,
        },
    ]

    chunks = chunk_source(
        source,
        repository_id="octo/repo",
        commit_hash="abc",
        path="worker.py",
        chunk_lines=80,
        overlap_lines=5,
        symbols=symbols,
    )

    by_range = {(chunk.start_line, chunk.end_line): chunk for chunk in chunks}
    assert (2, 5) in by_range
    assert "class Worker:" in by_range[(2, 5)].text
    assert "def run(self):" in by_range[(2, 5)].text
    assert (7, 8) in by_range
    assert "def helper():" in by_range[(7, 8)].text


def test_large_structural_definition_is_split_with_bounded_overlap() -> None:
    source = "\n".join(f"line_{number}" for number in range(1, 11))
    symbols = [
        {
            "name": "large_function",
            "qualified_name": "large_function",
            "type": "function",
            "class_name": None,
            "start_line": 2,
            "end_line": 9,
        }
    ]

    chunks = chunk_source(
        source,
        repository_id="octo/repo",
        commit_hash="abc",
        path="large.py",
        chunk_lines=3,
        overlap_lines=1,
        symbols=symbols,
    )

    structural_chunks = [chunk for chunk in chunks if 2 <= chunk.start_line <= 9]
    assert [(chunk.start_line, chunk.end_line) for chunk in structural_chunks] == [
        (2, 4),
        (4, 6),
        (6, 8),
        (8, 9),
    ]
    assert all(chunk.repository_id == "octo/repo" for chunk in structural_chunks)
    assert all(chunk.commit_hash == "abc" for chunk in structural_chunks)
    assert all(chunk.content_hash for chunk in structural_chunks)


def test_missing_or_unusable_symbols_fall_back_to_line_chunking() -> None:
    source = "\n".join(f"line-{number}" for number in range(1, 7))

    chunks = chunk_source(
        source,
        repository_id="octo/repo",
        commit_hash="abc",
        path="plain.py",
        chunk_lines=3,
        overlap_lines=1,
        symbols=[],
    )

    assert [(chunk.start_line, chunk.end_line) for chunk in chunks] == [
        (1, 3),
        (3, 5),
        (5, 6),
    ]


def test_invalid_symbol_ranges_fall_back_to_line_chunking() -> None:
    source = "\n".join(f"line-{number}" for number in range(1, 7))
    symbols = [
        {
            "name": "broken",
            "qualified_name": "broken",
            "type": "function",
            "class_name": None,
            "start_line": 9,
            "end_line": 12,
        }
    ]

    chunks = chunk_source(
        source,
        repository_id="octo/repo",
        commit_hash="abc",
        path="plain.py",
        chunk_lines=3,
        overlap_lines=1,
        symbols=symbols,
    )

    assert [(chunk.start_line, chunk.end_line) for chunk in chunks] == [
        (1, 3),
        (3, 5),
        (5, 6),
    ]

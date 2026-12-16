"""Bounded, provenance-preserving Python repository retrieval."""

from __future__ import annotations

import hashlib
import re
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

from app.agents.ast_analyzer import analyze_python_source
from app.config import Settings, get_settings
from app.services.repository import RepositoryService


class EmbeddingProvider(Protocol):
    """Optional provider used only when semantic retrieval is configured."""

    def embed(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


@dataclass(frozen=True)
class RetrievalChunk:
    """A source chunk with complete repository provenance."""

    repository_id: str
    commit_hash: str
    path: str
    start_line: int
    end_line: int
    content_hash: str
    text: str
    embedding: tuple[float, ...] | None = None

    def as_dict(self) -> dict:
        """Return the stable structure passed to later workflow stages."""

        return {
            "repository_id": self.repository_id,
            "commit_hash": self.commit_hash,
            "path": self.path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "content_hash": self.content_hash,
            "content": self.text,
        }


@dataclass
class RetrievalIndex:
    """An in-memory repository-scoped retrieval index."""

    repository_id: str
    commit_hash: str
    chunks: list[RetrievalChunk]
    mode: str = "exact"
    file_structures: dict[str, dict] = field(default_factory=dict)
    dependency_graph: dict[str, list[str]] = field(default_factory=dict)
    vector_store: "ChromaVectorStore | None" = None


class SentenceTransformerEmbeddingProvider:
    """Lazy CPU embedding provider for the configured Sentence Transformer."""

    def __init__(
        self,
        *,
        model_name: str | None = None,
        batch_size: int | None = None,
        device: str | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.model_name = model_name or self.settings.embedding_model_name
        self.batch_size = batch_size or self.settings.embedding_batch_size
        self.device = device or self.settings.embedding_device
        if self.batch_size <= 0:
            raise ValueError("embedding batch size must be positive")

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = _load_embedding_model(self.model_name, self.device)
        vectors = model.encode(
            texts,
            batch_size=self.batch_size,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [[float(value) for value in vector] for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        if not text.strip():
            raise ValueError("query must be non-empty")
        return self.embed([text])[0]


@lru_cache(maxsize=2)
def _load_embedding_model(model_name: str, device: str) -> Any:
    """Load each configured embedding model once per API process."""
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name, device=device)


class ChromaVectorStore:
    """Small persistent Chroma adapter scoped to one repository."""

    def __init__(
        self,
        persist_directory: str | Path,
        repository_id: str,
        embedding_model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
    ) -> None:
        import chromadb

        if not repository_id.strip():
            raise ValueError("repository_id must be non-empty")
        self.repository_id = repository_id
        self.client = chromadb.PersistentClient(path=str(Path(persist_directory)))
        collection_key = f"{repository_id}:{embedding_model_name}"
        suffix = hashlib.sha256(collection_key.encode("utf-8")).hexdigest()[:24]
        self.collection = self.client.get_or_create_collection(
            name=f"repo_{suffix}",
            metadata={"hnsw:space": "cosine"},
        )

    @staticmethod
    def _id(chunk: RetrievalChunk) -> str:
        return _chunk_vector_id(chunk)

    def existing_embeddings(
        self, chunks: list[RetrievalChunk]
    ) -> dict[str, list[float]]:
        ids = [self._id(chunk) for chunk in chunks]
        if not ids:
            return {}
        result = self.collection.get(ids=ids, include=["embeddings"])
        embeddings = result.get("embeddings")
        if embeddings is None:
            return {}
        return {
            chunk_id: [float(value) for value in vector]
            for chunk_id, vector in zip(result.get("ids", []), embeddings, strict=False)
            if vector is not None
        }

    def upsert(self, chunks: list[RetrievalChunk]) -> None:
        # Never persist empty or whitespace-only source documents.
        chunks = [chunk for chunk in chunks if chunk.text.strip()]
        if not chunks:
            return
        self.collection.upsert(
            ids=[self._id(chunk) for chunk in chunks],
            documents=[chunk.text for chunk in chunks],
            embeddings=[list(chunk.embedding or ()) for chunk in chunks],
            metadatas=[
                {
                    "repository_id": chunk.repository_id,
                    "commit_hash": chunk.commit_hash,
                    "path": chunk.path,
                    "start_line": chunk.start_line,
                    "end_line": chunk.end_line,
                    "content_hash": chunk.content_hash,
                }
                for chunk in chunks
            ],
        )
        self.prune(chunks, commit_hash=chunks[0].commit_hash)

    def prune(self, chunks: list[RetrievalChunk], *, commit_hash: str) -> None:
        """Remove stale records for this repository commit only."""
        current_ids = {self._id(chunk) for chunk in chunks}
        existing = self.collection.get(
            where={
                "$and": [
                    {"repository_id": self.repository_id},
                    {"commit_hash": commit_hash},
                ]
            },
            include=["metadatas"],
        )
        stale_ids = [
            item_id for item_id in existing.get("ids", []) if item_id not in current_ids
        ]
        if stale_ids:
            self.collection.delete(ids=stale_ids)

    def query(
        self, query_embedding: list[float], *, commit_hash: str, limit: int
    ) -> list[str]:
        if limit <= 0:
            return []
        result = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=limit,
            where={
                "$and": [
                    {"repository_id": self.repository_id},
                    {"commit_hash": commit_hash},
                ]
            },
            include=["distances"],
        )
        ids = result.get("ids") or []
        return list(ids[0]) if ids else []


def chunk_source(
    text: str,
    *,
    repository_id: str,
    commit_hash: str,
    path: str,
    chunk_lines: int = 80,
    overlap_lines: int = 10,
    symbols: list[dict] | None = None,
) -> list[RetrievalChunk]:
    """Chunk source by top-level AST definitions when available.

    Files without usable AST symbols retain the existing bounded line-based
    chunking behavior. Large definitions are split into bounded line chunks.
    """

    if chunk_lines <= 0:
        raise ValueError("chunk_lines must be positive")
    if overlap_lines < 0 or overlap_lines >= chunk_lines:
        raise ValueError(
            "overlap_lines must be non-negative and smaller than chunk_lines"
        )

    lines = text.splitlines()
    if not lines:
        return []

    if symbols:
        structural_chunks = _structural_chunks(
            lines,
            symbols=symbols,
            repository_id=repository_id,
            commit_hash=commit_hash,
            path=path,
            chunk_lines=chunk_lines,
            overlap_lines=overlap_lines,
        )
        if structural_chunks:
            return structural_chunks

    return _line_chunks(
        lines,
        start=0,
        end=len(lines),
        repository_id=repository_id,
        commit_hash=commit_hash,
        path=path,
        chunk_lines=chunk_lines,
        overlap_lines=overlap_lines,
    )


def _line_chunks(
    lines: list[str],
    *,
    start: int,
    end: int,
    repository_id: str,
    commit_hash: str,
    path: str,
    chunk_lines: int,
    overlap_lines: int,
) -> list[RetrievalChunk]:
    """Create bounded chunks for the half-open line interval [start, end)."""

    chunks: list[RetrievalChunk] = []
    cursor = start
    while cursor < end:
        next_cursor = min(cursor + chunk_lines, end)
        content = "\n".join(lines[cursor:next_cursor])
        if content.strip():
            chunks.append(
                RetrievalChunk(
                    repository_id=repository_id,
                    commit_hash=commit_hash,
                    path=path,
                    start_line=cursor + 1,
                    end_line=next_cursor,
                    content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                    text=content,
                )
            )
        if next_cursor == end:
            break
        cursor = next_cursor - overlap_lines
    return chunks


def _structural_chunks(
    lines: list[str],
    *,
    symbols: list[dict],
    repository_id: str,
    commit_hash: str,
    path: str,
    chunk_lines: int,
    overlap_lines: int,
) -> list[RetrievalChunk]:
    """Prefer complete top-level classes/functions and retain module-level gaps."""

    definitions: list[tuple[int, int]] = []
    for symbol in symbols:
        if not isinstance(symbol, dict):
            continue
        if symbol.get("type") not in {"class", "function", "async_function", "method"}:
            continue

        try:
            first_line = int(symbol["start_line"])
            last_line = int(symbol["end_line"])
        except (KeyError, TypeError, ValueError):
            continue

        first_line = max(1, first_line)
        last_line = min(len(lines), last_line)
        if first_line <= last_line:
            definitions.append((first_line - 1, last_line))

    definitions.sort()
    if not definitions:
        return []

    # Top-level definitions should be disjoint. Normalize unexpected overlaps
    # so malformed metadata cannot create duplicate source ranges.
    normalized: list[tuple[int, int]] = []
    covered_until = 0
    for first, last in definitions:
        first = max(first, covered_until)
        if first >= last:
            continue
        normalized.append((first, last))
        covered_until = last

    if not normalized:
        return []

    chunks: list[RetrievalChunk] = []
    cursor = 0
    for first, last in normalized:
        if cursor < first:
            chunks.extend(
                _line_chunks(
                    lines,
                    start=cursor,
                    end=first,
                    repository_id=repository_id,
                    commit_hash=commit_hash,
                    path=path,
                    chunk_lines=chunk_lines,
                    overlap_lines=overlap_lines,
                )
            )

        chunks.extend(
            _line_chunks(
                lines,
                start=first,
                end=last,
                repository_id=repository_id,
                commit_hash=commit_hash,
                path=path,
                chunk_lines=chunk_lines,
                overlap_lines=overlap_lines,
            )
        )
        cursor = last

    if cursor < len(lines):
        chunks.extend(
            _line_chunks(
                lines,
                start=cursor,
                end=len(lines),
                repository_id=repository_id,
                commit_hash=commit_hash,
                path=path,
                chunk_lines=chunk_lines,
                overlap_lines=overlap_lines,
            )
        )

    return sorted(chunks, key=lambda chunk: (chunk.start_line, chunk.end_line))


def build_index(
    repository_path: Path,
    *,
    repository_id: str,
    commit_hash: str | None = None,
    settings: Settings | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    vector_store: ChromaVectorStore | None = None,
    chunk_lines: int = 80,
    overlap_lines: int = 10,
    max_chunks_per_file: int | None = None,
) -> RetrievalIndex:
    """Build a bounded index with source chunks and AST metadata.

    The repository service bounds the number of eligible Python files and
    enforces ignored-directory, symlink, and path-containment rules. Each file
    is additionally bounded by ``max_file_bytes``. AST parsing is static:
    repository code is never imported or executed.
    """

    settings = settings or get_settings()
    chunk_limit = (
        settings.max_chunks_per_file
        if max_chunks_per_file is None
        else max_chunks_per_file
    )
    if chunk_limit <= 0:
        raise ValueError("max_chunks_per_file must be positive")
    service = RepositoryService(settings)
    root = repository_path.resolve()
    resolved_commit = commit_hash or repository_commit(root)

    chunks: list[RetrievalChunk] = []
    file_structures: dict[str, dict] = {}

    for path in service.get_repository_tree(root):
        file_path = root.joinpath(*path.split("/"))

        try:
            if file_path.stat().st_size > settings.max_file_bytes:
                continue
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        file_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()

        structure = analyze_python_source(text, path=path)
        file_structures[path] = {
            **structure,
            "repository_id": repository_id,
            "commit_hash": resolved_commit,
            "content_hash": file_hash,
        }

        # Keep the repository-file limit (enforced by RepositoryService) and
        # the per-file chunk limit independent. A large source file must not
        # create an unbounded number of retrieval records.
        file_chunks = chunk_source(
            text,
            repository_id=repository_id,
            commit_hash=resolved_commit,
            path=path,
            chunk_lines=chunk_lines,
            overlap_lines=overlap_lines,
            symbols=(
                structure.get("symbols", [])
                if structure.get("parse_error") is None
                else None
            ),
        )

        selected_file_chunks = _select_bounded_chunks(
            file_chunks,
            chunk_limit,
            symbols=(
                structure.get("symbols", [])
                if structure.get("parse_error") is None
                else None
            ),
        )

        chunks.extend(chunk for chunk in selected_file_chunks if chunk.text.strip())

    # Keep the embedding and vector-store boundary defensive even if another
    # chunk producer is introduced later.
    chunks = [chunk for chunk in chunks if chunk.text.strip()]

    mode = "exact"
    if embedding_provider is not None and chunks:
        # A vector-store read failure should not prevent fresh local embeddings.
        existing: dict[str, list[float]] = {}
        if vector_store is not None:
            try:
                existing = vector_store.existing_embeddings(chunks)
            except Exception:
                existing = {}

        missing_chunks = [
            chunk for chunk in chunks if _chunk_vector_id(chunk) not in existing
        ]
        try:
            new_vectors = (
                embedding_provider.embed([chunk.text for chunk in missing_chunks])
                if missing_chunks
                else []
            )
            if len(new_vectors) != len(missing_chunks):
                raise ValueError("embedding count does not match chunk count")
            if any(not vector for vector in new_vectors):
                raise ValueError("embedding vectors must not be empty")
            dimensions = {len(vector) for vector in new_vectors}
            if len(dimensions) > 1:
                raise ValueError("embedding dimensions must be consistent")
            generated = {
                _chunk_vector_id(chunk): vector
                for chunk, vector in zip(missing_chunks, new_vectors, strict=True)
            }
        except Exception:
            mode = "exact_fallback"
            vector_store = None
        else:
            chunks = [
                RetrievalChunk(
                    **{
                        **chunk.__dict__,
                        "embedding": tuple(
                            existing.get(_chunk_vector_id(chunk))
                            or generated[_chunk_vector_id(chunk)]
                        ),
                    }
                )
                for chunk in chunks
            ]
            if vector_store is not None:
                try:
                    vector_store.upsert(chunks)
                except Exception:
                    # In-memory cosine ranking remains available if persistence fails.
                    vector_store = None
            mode = "semantic"
    elif vector_store is not None and not chunks:
        # An empty index must not leave stale vectors for this commit.
        try:
            vector_store.prune([], commit_hash=resolved_commit)
        except Exception:
            vector_store = None
    elif chunks:
        # Do not expose a store that was not populated by this index build.
        vector_store = None

    return RetrievalIndex(
        repository_id=repository_id,
        commit_hash=resolved_commit,
        chunks=chunks,
        mode=mode,
        file_structures=file_structures,
        dependency_graph=build_dependency_graph(file_structures),
        vector_store=vector_store,
    )


def _chunk_vector_id(chunk: RetrievalChunk) -> str:
    """Return the stable identity shared by persistent vector storage."""
    identity = "\0".join(
        (
            chunk.repository_id,
            chunk.commit_hash,
            chunk.path,
            str(chunk.start_line),
            str(chunk.end_line),
            chunk.content_hash,
        )
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _select_bounded_chunks(
    chunks: list[RetrievalChunk],
    limit: int,
    *,
    symbols: list[dict] | None = None,
) -> list[RetrievalChunk]:
    """Select a deterministic subset while retaining AST definition coverage.

    Chunks containing AST definition starts are structural anchors.
    Anchors are selected first (evenly if they exceed the budget); remaining
    slots are filled evenly from other chunks. Without anchors, the original
    evenly distributed selection is preserved.
    """
    if limit <= 0:
        raise ValueError("chunk limit must be positive")
    if len(chunks) <= limit:
        return chunks
    if limit == 1:
        return [chunks[0]]

    structural_indices: list[int] = []
    for symbol in symbols or []:
        if not isinstance(symbol, dict):
            continue
        if symbol.get("type") not in {"class", "function", "async_function", "method"}:
            continue
        try:
            start_line = int(symbol["start_line"])
        except (KeyError, TypeError, ValueError):
            continue

        index = next(
            (
                position
                for position, chunk in enumerate(chunks)
                if chunk.start_line <= start_line <= chunk.end_line
            ),
            None,
        )
        if index is not None and index not in structural_indices:
            structural_indices.append(index)

    if not structural_indices:
        positions = [
            round(position * (len(chunks) - 1) / (limit - 1))
            for position in range(limit)
        ]
        return [chunks[index] for index in positions]

    structural_indices.sort()
    if len(structural_indices) > limit:
        positions = [
            round(position * (len(structural_indices) - 1) / (limit - 1))
            for position in range(limit)
        ]
        selected_indices = [structural_indices[position] for position in positions]
        return [chunks[index] for index in selected_indices]

    selected = set(structural_indices)
    remaining_slots = limit - len(selected)
    remaining = [index for index in range(len(chunks)) if index not in selected]
    if remaining_slots >= len(remaining):
        selected.update(remaining)
    elif remaining_slots == 1:
        selected.add(remaining[len(remaining) // 2])
    elif remaining_slots > 1:
        positions = [
            round(position * (len(remaining) - 1) / (remaining_slots - 1))
            for position in range(remaining_slots)
        ]
        selected.update(remaining[position] for position in positions)

    return [chunks[index] for index in sorted(selected)]


_MAX_DEPENDENCIES_PER_FILE = 50


def build_dependency_graph(
    file_structures: dict[str, dict],
    *,
    max_dependencies_per_file: int = _MAX_DEPENDENCIES_PER_FILE,
) -> dict[str, list[str]]:
    """Resolve statically extracted imports to files in this repository.

    The graph is repository-local: third-party imports and unresolved modules
    are ignored. Paths are normalized as POSIX repository-relative paths.
    Each source file has a bounded, deterministic list of dependency targets.
    No repository code is imported or executed.
    """
    if max_dependencies_per_file < 0:
        raise ValueError("max_dependencies_per_file must be non-negative")

    module_to_path: dict[str, str] = {}
    valid_paths: list[str] = []

    for raw_path in file_structures:
        module_name = _module_name_for_path(raw_path)
        if module_name is None:
            continue
        valid_paths.append(raw_path)
        # A repository cannot normally contain two files for one module.
        # Keep the lexicographically first path if malformed input does.
        existing = module_to_path.get(module_name)
        if existing is None or raw_path < existing:
            module_to_path[module_name] = raw_path

    graph: dict[str, list[str]] = {}
    for source_path in sorted(valid_paths):
        structure = file_structures.get(source_path) or {}
        imports = structure.get("imports", [])
        targets: set[str] = set()

        if isinstance(imports, list):
            for import_info in imports:
                if not isinstance(import_info, dict):
                    continue
                targets.update(
                    _resolve_import_targets(
                        source_path,
                        import_info,
                        module_to_path,
                    )
                )

        targets.discard(source_path)
        graph[source_path] = sorted(targets)[:max_dependencies_per_file]

    return graph


def _module_name_for_path(path: str) -> str | None:
    """Convert a safe repository-relative Python path into a module name."""
    if not isinstance(path, str) or not path or "\\" in path:
        return None

    pure_path = PurePosixPath(path)
    if pure_path.is_absolute() or ".." in pure_path.parts:
        return None
    if pure_path.suffix != ".py":
        return None

    parts = list(pure_path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    if any(not part.isidentifier() for part in parts):
        return None
    return ".".join(parts)


def _resolve_import_targets(
    source_path: str,
    import_info: dict,
    module_to_path: dict[str, str],
) -> set[str]:
    """Resolve one AST import record to one or more local Python files."""
    import_type = import_info.get("type")
    module = import_info.get("module", "")
    name = import_info.get("name")
    level = import_info.get("level", 0)

    if not isinstance(module, str) or not isinstance(name, (str, type(None))):
        return set()
    if not isinstance(level, int) or level < 0:
        return set()

    if import_type == "import":
        target = module_to_path.get(module)
        return {target} if target else set()

    if import_type != "from_import":
        return set()

    if level:
        package_parts = _package_parts_for_path(source_path)
        # Relative imports require the source file to belong to a package.
        if not package_parts:
            return set()
        ascend = level - 1
        if ascend > len(package_parts):
            return set()
        base_parts = package_parts[: len(package_parts) - ascend]
        if module:
            module_parts = module.split(".")
            if any(not part.isidentifier() for part in module_parts):
                return set()
            base_parts.extend(module_parts)
        base_module = ".".join(base_parts)
    else:
        if module:
            module_parts = module.split(".")
            if any(not part.isidentifier() for part in module_parts):
                return set()
            base_module = ".".join(module_parts)
        else:
            base_module = ""

    targets: set[str] = set()
    base_target = module_to_path.get(base_module)
    if base_target:
        targets.add(base_target)

    # "from package import child" may import a child module. Resolve it only
    # when that child is an indexed repository file; otherwise it is a symbol.
    if name and name != "*" and name.isidentifier():
        child_module = f"{base_module}.{name}" if base_module else name
        child_target = module_to_path.get(child_module)
        if child_target:
            targets.add(child_target)

    return targets


def _package_parts_for_path(source_path: str) -> list[str]:
    """Return the containing package for relative-import resolution."""
    pure_path = PurePosixPath(source_path)
    parts = list(pure_path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        package_parts = parts
    else:
        package_parts = parts[:-1]
    if any(not part.isidentifier() for part in package_parts):
        return []
    return package_parts


def retrieve_semantic(
    index: RetrievalIndex,
    query: str,
    *,
    embedding_provider: EmbeddingProvider | None = None,
    limit: int = 5,
    max_context_chars: int = 30000,
) -> list[dict]:
    """Retrieve semantically when configured, otherwise use exact fallback."""

    if not query.strip():
        raise ValueError("query must be non-empty")
    if limit <= 0 or max_context_chars <= 0:
        raise ValueError("retrieval limits must be positive")
    if embedding_provider is None or not any(chunk.embedding for chunk in index.chunks):
        return _exact_results(index, query, limit, max_context_chars)

    try:
        query_vector = embedding_provider.embed_query(query)
    except Exception:
        return _exact_results(index, query, limit, max_context_chars)

    ranked: list[RetrievalChunk]
    if index.vector_store is not None:
        try:
            ranked_ids = index.vector_store.query(
                query_vector,
                commit_hash=index.commit_hash,
                limit=min(len(index.chunks), limit),
            )
            chunks_by_id = {_chunk_vector_id(chunk): chunk for chunk in index.chunks}
            ranked = [
                chunks_by_id[item_id]
                for item_id in ranked_ids
                if item_id in chunks_by_id
            ]
        except Exception:
            ranked = sorted(
                index.chunks,
                key=lambda chunk: _cosine_similarity(
                    query_vector, chunk.embedding or ()
                ),
                reverse=True,
            )
    else:
        ranked = sorted(
            index.chunks,
            key=lambda chunk: _cosine_similarity(query_vector, chunk.embedding or ()),
            reverse=True,
        )
    return _bounded_unique_results(ranked, limit, max_context_chars)


def _retrieval_tokens(text: str) -> list[str]:
    """Tokenize natural-language terms and split Python snake/camel identifiers."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    identifiers = re.findall(r"[a-zA-Z][a-zA-Z0-9_]*", text.casefold())
    return [
        part for identifier in identifiers for part in identifier.split("_") if part
    ]


def _bm25_scores(index: RetrievalIndex, query: str) -> dict[str, float]:
    """Return non-negative, corpus-relative BM25 scores keyed by chunk identity."""
    if not index.chunks:
        return {}
    query_tokens = _retrieval_tokens(query)
    if not query_tokens:
        return {}

    corpus = [_retrieval_tokens(chunk.text) for chunk in index.chunks]
    if not any(corpus):
        return {}

    try:
        from rank_bm25 import BM25Okapi

        raw_scores = BM25Okapi(corpus).get_scores(query_tokens)
    except (ImportError, ValueError, ZeroDivisionError):
        query_terms = set(query_tokens)
        raw_scores = [float(len(query_terms.intersection(tokens))) for tokens in corpus]

    # BM25Okapi's IDF can be zero or negative on tiny repositories (for
    # example, a term occurring in half of a two-document corpus). Clamping
    # those scores to zero would discard genuine lexical matches. Fall back
    # to normalized token overlap only when BM25 produces no positive score.
    if max((float(score) for score in raw_scores), default=0.0) <= 0.0:
        query_terms = set(query_tokens)
        raw_scores = [float(len(query_terms.intersection(tokens))) for tokens in corpus]

    scores = {
        _chunk_vector_id(chunk): max(0.0, float(score))
        for chunk, score in zip(index.chunks, raw_scores, strict=True)
    }
    maximum = max(scores.values(), default=0.0)
    if maximum > 0:
        scores = {key: score / maximum for key, score in scores.items()}
    return scores


def retrieve_hybrid(
    index: RetrievalIndex,
    query: str,
    *,
    embedding_provider: EmbeddingProvider | None = None,
    limit: int = 5,
    max_context_chars: int = 30000,
    candidate_limit: int = 100,
    lexical_weight: float = 0.4,
    semantic_weight: float = 0.6,
) -> list[dict]:
    """Rank chunks using normalized BM25 and semantic similarity scores.

    BM25 and semantic candidates are independently bounded before fusion.
    When embeddings are unavailable, lexical scores are used alone. The
    returned public record shape remains unchanged and retains provenance.
    """
    if not query.strip():
        raise ValueError("query must be non-empty")
    if limit <= 0 or max_context_chars <= 0:
        raise ValueError("retrieval limits must be positive")
    if candidate_limit <= 0:
        raise ValueError("candidate_limit must be positive")
    if lexical_weight < 0 or semantic_weight < 0:
        raise ValueError("retrieval weights must be non-negative")
    if lexical_weight + semantic_weight <= 0:
        raise ValueError("at least one retrieval weight must be positive")

    lexical_scores = _bm25_scores(index, query)
    chunks_by_id = {_chunk_vector_id(chunk): chunk for chunk in index.chunks}
    lexical_ids = sorted(
        (item_id for item_id, score in lexical_scores.items() if score > 0),
        key=lambda item_id: (-lexical_scores[item_id], item_id),
    )[:candidate_limit]

    semantic_scores: dict[str, float] = {}
    semantic_available = embedding_provider is not None and any(
        chunk.embedding for chunk in index.chunks
    )
    if semantic_available:
        try:
            query_vector = embedding_provider.embed_query(query)
            scored = [
                (
                    _chunk_vector_id(chunk),
                    (_cosine_similarity(query_vector, chunk.embedding or ()) + 1.0)
                    / 2.0,
                )
                for chunk in index.chunks
                if chunk.embedding
            ]
            scored.sort(key=lambda pair: (-pair[1], pair[0]))
            semantic_scores = dict(scored[:candidate_limit])
        except Exception:
            semantic_available = False

    candidate_ids = set(lexical_ids) | set(semantic_scores)
    if not candidate_ids:
        return _exact_results(index, query, limit, max_context_chars)

    if not semantic_available:
        effective_lexical_weight, effective_semantic_weight = 1.0, 0.0
    else:
        total_weight = lexical_weight + semantic_weight
        effective_lexical_weight = lexical_weight / total_weight
        effective_semantic_weight = semantic_weight / total_weight

    ranked_ids = sorted(
        candidate_ids,
        key=lambda item_id: (
            -(
                effective_lexical_weight * lexical_scores.get(item_id, 0.0)
                + effective_semantic_weight * semantic_scores.get(item_id, 0.0)
            ),
            item_id,
        ),
    )
    ranked_records: list[dict[str, Any]] = []
    for item_id in ranked_ids:
        chunk = chunks_by_id.get(item_id)
        if chunk is None:
            continue
        record = chunk.as_dict()
        record["keyword_score"] = round(lexical_scores.get(item_id, 0.0), 6)
        if semantic_available:
            record["semantic_score"] = round(semantic_scores.get(item_id, 0.0), 6)
        record["relevance_score"] = round(
            effective_lexical_weight * lexical_scores.get(item_id, 0.0)
            + effective_semantic_weight * semantic_scores.get(item_id, 0.0),
            6,
        )
        ranked_records.append(record)
    return _bounded_unique_dict_results(ranked_records, limit, max_context_chars)


def retrieve_with_dependencies(
    index: RetrievalIndex,
    query: str,
    *,
    embedding_provider: EmbeddingProvider | None = None,
    limit: int = 5,
    max_context_chars: int = 30000,
    dependency_depth: int = 1,
    max_dependency_files: int = 5,
    max_chunks_per_dependency: int = 2,
) -> list[dict]:
    """Retrieve relevant chunks and bounded context from local dependencies.

    Initial results use the existing hybrid retrieval behavior. Dependency
    expansion is breadth-first, deterministic, repository-local, and bounded
    by depth, file count, per-file chunk count, and the shared context budget.
    Returned records retain the original chunk provenance.
    """
    if dependency_depth < 0:
        raise ValueError("dependency_depth must be non-negative")
    if max_dependency_files < 0:
        raise ValueError("max_dependency_files must be non-negative")
    if max_chunks_per_dependency <= 0:
        raise ValueError("max_chunks_per_dependency must be positive")

    initial = retrieve_hybrid(
        index,
        query,
        embedding_provider=embedding_provider,
        limit=limit,
        max_context_chars=max_context_chars,
    )
    if dependency_depth == 0 or max_dependency_files == 0 or not initial:
        return initial

    chunks_by_path: dict[str, list[RetrievalChunk]] = {}
    for chunk in index.chunks:
        if (
            chunk.repository_id == index.repository_id
            and chunk.commit_hash == index.commit_hash
        ):
            chunks_by_path.setdefault(chunk.path, []).append(chunk)

    # A graph target must be an indexed source file with retrievable chunks.
    valid_paths = set(chunks_by_path)
    graph = index.dependency_graph
    seeds = sorted({item["path"] for item in initial if item["path"] in valid_paths})

    visited = set(seeds)
    frontier = seeds
    dependency_paths: list[str] = []

    for _ in range(dependency_depth):
        next_frontier: list[str] = []
        for source_path in frontier:
            targets = graph.get(source_path, [])
            if not isinstance(targets, list):
                continue
            for target in sorted(set(t for t in targets if isinstance(t, str))):
                if target in valid_paths and target not in visited:
                    visited.add(target)
                    next_frontier.append(target)
                    dependency_paths.append(target)
                    if len(dependency_paths) >= max_dependency_files:
                        break
            if len(dependency_paths) >= max_dependency_files:
                break
        if len(dependency_paths) >= max_dependency_files or not next_frontier:
            break
        frontier = next_frontier

    results = list(initial)
    seen = {
        (item["path"], item["start_line"], item["end_line"], item["content_hash"])
        for item in results
    }
    used_chars = sum(len(item["content"]) for item in results)

    for dependency_path in dependency_paths:
        dependency_chunks = sorted(
            chunks_by_path[dependency_path],
            key=lambda chunk: (chunk.start_line, chunk.end_line, chunk.content_hash),
        )
        added_for_file = 0
        for chunk in dependency_chunks:
            key = (chunk.path, chunk.start_line, chunk.end_line, chunk.content_hash)
            if key in seen:
                continue
            item = chunk.as_dict()
            content_size = len(item["content"])
            if used_chars + content_size > max_context_chars:
                continue
            results.append(item)
            seen.add(key)
            used_chars += content_size
            added_for_file += 1
            if added_for_file >= max_chunks_per_dependency:
                break

    return results


def repository_commit(repository_path: Path) -> str:
    """Read the pinned commit without executing repository code."""

    try:
        result = subprocess.run(
            ["git", "-C", str(repository_path), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
            shell=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("repository commit could not be determined") from exc
    commit = result.stdout.strip()
    if not commit:
        raise ValueError("repository commit could not be determined")
    return commit


def _exact_results(
    index: RetrievalIndex,
    query: str,
    limit: int,
    max_context_chars: int,
) -> list[dict]:
    query_lower = query.casefold()
    ranked = sorted(
        (chunk for chunk in index.chunks if query_lower in chunk.text.casefold()),
        key=lambda chunk: (chunk.path, chunk.start_line),
    )
    return _bounded_unique_results(ranked, limit, max_context_chars)


def _bounded_unique_results(
    chunks: list[RetrievalChunk],
    limit: int,
    max_context_chars: int,
) -> list[dict]:
    return _bounded_unique_dict_results(
        [chunk.as_dict() for chunk in chunks],
        limit,
        max_context_chars,
    )


def _bounded_unique_dict_results(
    items: list[dict],
    limit: int,
    max_context_chars: int,
) -> list[dict]:
    results: list[dict] = []
    seen: set[tuple[str, int, int, str]] = set()
    total_chars = 0
    for item in items:
        key = (
            item["path"],
            item["start_line"],
            item["end_line"],
            item["content_hash"],
        )
        if key in seen:
            continue
        content_size = len(item["content"])
        if total_chars + content_size > max_context_chars:
            continue
        seen.add(key)
        results.append(item)
        total_chars += content_size
        if len(results) >= limit:
            break
    return results


def _cosine_similarity(left: list[float], right: tuple[float, ...]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    left_norm = sum(value * value for value in left) ** 0.5
    right_norm = sum(value * value for value in right) ** 0.5
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / (
        left_norm * right_norm
    )

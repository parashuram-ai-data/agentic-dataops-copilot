"""Runbook RAG: chunking, embeddings, and vector search.

Offline by default: a deterministic hashing embedder + in-memory cosine
store, so the whole system runs and tests without API keys. The same
interfaces back the production path — Azure OpenAI embeddings and a
pgvector store — selected by configuration, not code changes.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.schemas import RunbookHit

RUNBOOK_DIR = Path(__file__).resolve().parent.parent / "data" / "runbooks"
_TOKEN = re.compile(r"[a-z0-9]+")


@dataclass
class Chunk:
    citation_id: str
    source_file: str
    text: str


def chunk_markdown(source_file: str, text: str, max_chars: int = 600) -> list[Chunk]:
    """Split a runbook into paragraph chunks with stable citation ids."""
    stem = Path(source_file).stem
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks: list[Chunk] = []
    buffer = ""
    for para in paragraphs:
        if buffer and len(buffer) + len(para) + 2 > max_chars:
            chunks.append(
                Chunk(f"runbook:{stem}#{len(chunks)}", source_file, buffer)
            )
            buffer = para
        else:
            buffer = f"{buffer}\n\n{para}" if buffer else para
    if buffer:
        chunks.append(Chunk(f"runbook:{stem}#{len(chunks)}", source_file, buffer))
    return chunks


def load_runbook_chunks(runbook_dir: Path = RUNBOOK_DIR) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(runbook_dir.glob("*.md")):
        chunks.extend(chunk_markdown(path.name, path.read_text(encoding="utf-8")))
    return chunks


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashingEmbedder:
    """Deterministic bag-of-words hashing embedder (offline baseline)."""

    def __init__(self, dimensions: int = 256) -> None:
        self.dimensions = dimensions

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dimensions
            for token in _TOKEN.findall(text.lower()):
                digest = hashlib.md5(token.encode()).digest()
                vec[int.from_bytes(digest[:4], "little") % self.dimensions] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


class AzureOpenAIEmbedder:
    """Azure OpenAI embeddings. Requires the ``llm`` extra and env config."""

    def __init__(self, deployment: str | None = None) -> None:
        self.deployment = deployment or os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT")
        if not self.deployment:
            raise RuntimeError(
                "AZURE_OPENAI_EMBEDDING_DEPLOYMENT is not set; "
                "cannot use Azure OpenAI embeddings."
            )

    def embed(self, texts: list[str]) -> list[list[float]]:
        from openai import AzureOpenAI  # lazy: optional dependency

        client = AzureOpenAI(
            azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
            api_key=os.environ["AZURE_OPENAI_API_KEY"],
            api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        )
        response = client.embeddings.create(model=self.deployment, input=texts)
        return [item.embedding for item in response.data]


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm_a = math.sqrt(sum(x * x for x in a)) or 1.0
    norm_b = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (norm_a * norm_b)


class InMemoryVectorStore:
    """Cosine-similarity store over embedded chunks (default, offline)."""

    def __init__(self, chunks: list[Chunk], embedder: Embedder) -> None:
        self.chunks = chunks
        self.embedder = embedder
        self._vectors = embedder.embed([c.text for c in chunks]) if chunks else []

    def search(self, query: str, top_k: int = 3) -> list[RunbookHit]:
        if not self.chunks:
            return []
        query_vec = self.embedder.embed([query])[0]
        scored = sorted(
            (
                (_cosine(query_vec, vec), chunk)
                for vec, chunk in zip(self._vectors, self.chunks, strict=True)
            ),
            key=lambda pair: pair[0],
            reverse=True,
        )
        return [
            RunbookHit(
                citation_id=chunk.citation_id,
                source_file=chunk.source_file,
                text=chunk.text,
                score=round(score, 4),
            )
            for score, chunk in scored[:top_k]
        ]


class PgVectorStore:
    """PostgreSQL + pgvector store (production path, ``pgvector`` extra).

    Expects a table ``runbook_chunks(citation_id text primary key,
    source_file text, text text, embedding vector)``. Kept behind the same
    ``search`` interface as the in-memory store.
    """

    def __init__(self, dsn: str, embedder: Embedder) -> None:
        self.dsn = dsn
        self.embedder = embedder

    def search(self, query: str, top_k: int = 3) -> list[RunbookHit]:
        import psycopg  # lazy: optional dependency

        query_vec = self.embedder.embed([query])[0]
        vector_literal = "[" + ",".join(str(v) for v in query_vec) + "]"
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT citation_id, source_file, text,
                       1 - (embedding <=> %s::vector) AS score
                FROM runbook_chunks
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                (vector_literal, vector_literal, top_k),
            )
            rows = cur.fetchall()
        return [
            RunbookHit(citation_id=r[0], source_file=r[1], text=r[2], score=float(r[3]))
            for r in rows
        ]


def default_runbook_store() -> InMemoryVectorStore:
    return InMemoryVectorStore(load_runbook_chunks(), HashingEmbedder())

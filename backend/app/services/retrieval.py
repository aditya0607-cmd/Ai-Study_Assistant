"""Cosine retrieval over float32 embeddings stored in SQLite."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.llm.client import LLMClient
from app.models.entities import Chunk, Document


@dataclass
class SearchHit:
    chunk_id: int
    document_id: int
    document_name: str
    text: str
    locator: str
    page_number: int | None
    score: float

    def as_citation(self) -> dict[str, object]:
        snippet = " ".join(self.text.split())
        if len(snippet) > 240:
            snippet = snippet[:237].rstrip() + "..."
        return {
            "document_id": self.document_id,
            "document_name": self.document_name,
            "locator": self.locator,
            "page": self.page_number,
            "snippet": snippet,
            "score": round(self.score, 4),
        }


async def search_chunks(
    session: AsyncSession,
    client: LLMClient,
    query: str,
    *,
    document_id: int | None = None,
    top_k: int | None = None,
    min_score: float | None = None,
) -> list[SearchHit]:
    settings = get_settings()
    query = query.strip()
    if not query:
        return []
    embedding = await client.embed([query], input_type="query", kind="embedding:search")
    if not embedding.vectors:
        return []
    query_vector = np.asarray(embedding.vectors[0], dtype=np.float32)
    query_norm = float(np.linalg.norm(query_vector))
    if query_norm == 0:
        return []

    statement = (
        select(Chunk, Document.original_name)
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.embedding.is_not(None), Document.status == "ready")
    )
    if document_id is not None:
        statement = statement.where(Chunk.document_id == document_id)
    rows = (await session.execute(statement)).all()
    if not rows:
        return []

    hits: list[SearchHit] = []
    for chunk, document_name in rows:
        if not chunk.embedding:
            continue
        vector = np.frombuffer(chunk.embedding, dtype=np.float32)
        if vector.shape[0] != query_vector.shape[0]:
            continue
        denominator = query_norm * float(np.linalg.norm(vector))
        if denominator == 0:
            continue
        score = float(np.dot(query_vector, vector) / denominator)
        hits.append(
            SearchHit(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_name=document_name,
                text=chunk.text,
                locator=chunk.locator,
                page_number=chunk.page_start,
                score=score,
            )
        )

    hits.sort(key=lambda hit: hit.score, reverse=True)
    limit = top_k if top_k is not None else settings.retrieval_top_k
    threshold = min_score if min_score is not None else settings.retrieval_min_score
    filtered = [hit for hit in hits if hit.score >= threshold][:limit]
    return filtered or hits[: min(3, limit)]

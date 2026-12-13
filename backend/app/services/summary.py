"""Document summaries with map-reduce for long documents and DB caching."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.llm.client import LLMClient
from app.llm.prompts import (
    SUMMARY_MAP_SYSTEM,
    SUMMARY_REDUCE_SYSTEM,
    untrusted_block,
)
from app.models.entities import Chunk, Document, Summary, utcnow

SUMMARY_STYLE = "standard"


class DocumentNotReadyError(ValueError):
    pass


@dataclass
class PreparedSummary:
    document: Document
    chunks: list[Chunk]
    cached: Summary | None


async def load_for_summary(
    session: AsyncSession, document_id: int, *, force: bool = False
) -> PreparedSummary:
    document = await session.get(Document, document_id)
    if document is None:
        raise LookupError("Document not found.")
    if document.status != "ready":
        raise DocumentNotReadyError(
            "This document is not ready yet. Wait for indexing to finish."
        )
    chunks = list(
        (
            await session.execute(
                select(Chunk)
                .where(Chunk.document_id == document_id)
                .order_by(Chunk.chunk_index)
            )
        )
        .scalars()
        .all()
    )
    if not chunks:
        raise DocumentNotReadyError("This document has no indexed text.")
    cached = None
    if not force:
        cached = (
            await session.execute(
                select(Summary).where(
                    Summary.document_id == document_id,
                    Summary.style == SUMMARY_STYLE,
                )
            )
        ).scalar_one_or_none()
    return PreparedSummary(document=document, chunks=chunks, cached=cached)


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _excerpt(chunks: list[Chunk]) -> str:
    parts = [f"[{chunk.locator}] {chunk.text}" for chunk in chunks]
    return untrusted_block("document excerpts", "\n\n".join(parts))


def _batches(chunks: list[Chunk], budget: int) -> list[list[Chunk]]:
    batches: list[list[Chunk]] = []
    current: list[Chunk] = []
    used = 0
    for chunk in chunks:
        tokens = chunk.token_count or estimate_tokens(chunk.text)
        if current and used + tokens > budget:
            batches.append(current)
            current, used = [], 0
        current.append(chunk)
        used += tokens
    if current:
        batches.append(current)
    return batches


async def summary_events(
    prepared: PreparedSummary,
    *,
    client: LLMClient,
    session_factory,
    force: bool = False,
) -> AsyncIterator[dict[str, object]]:
    settings = get_settings()
    if prepared.cached is not None and not force:
        yield {"type": "summary", "content": prepared.cached.content, "cached": True}
        return

    total_tokens = sum(
        chunk.token_count or estimate_tokens(chunk.text) for chunk in prepared.chunks
    )
    excerpts = _excerpt(prepared.chunks)
    content = ""
    model = settings.llm_model_main

    if total_tokens > settings.summary_map_threshold_tokens:
        batches = _batches(prepared.chunks, settings.summary_map_batch_tokens)
        notes: list[str] = []
        for index, batch in enumerate(batches, start=1):
            yield {
                "type": "status",
                "message": f"Summarising part {index} of {len(batches)}...",
            }
            result = await client.chat(
                [
                    {"role": "system", "content": SUMMARY_MAP_SYSTEM},
                    {"role": "user", "content": _excerpt(batch)},
                ],
                model="fast",
                temperature=0.2,
                kind="summary:map",
            )
            notes.append(result.text)
        yield {"type": "status", "message": "Merging notes into a final summary..."}
        prompt = untrusted_block("partial notes", "\n\n---\n\n".join(notes))
        messages = [
            {"role": "system", "content": SUMMARY_REDUCE_SYSTEM},
            {"role": "user", "content": prompt},
        ]
    else:
        yield {"type": "status", "message": "Reading the document..."}
        messages = [
            {"role": "system", "content": SUMMARY_REDUCE_SYSTEM},
            {"role": "user", "content": excerpts},
        ]

    async for delta in client.stream(
        messages, model="main", temperature=0.25, kind="summary:reduce"
    ):
        content += delta
        yield {"type": "delta", "text": delta}

    if not content.strip():
        raise ValueError("The model returned an empty summary. Try again.")

    async with session_factory() as session:
        existing = (
            await session.execute(
                select(Summary).where(
                    Summary.document_id == prepared.document.id,
                    Summary.style == SUMMARY_STYLE,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            existing = Summary(
                document_id=prepared.document.id,
                style=SUMMARY_STYLE,
                content=content,
                model=model,
                prompt_version=settings.summary_prompt_version,
            )
            session.add(existing)
        else:
            existing.content = content
            existing.model = model
            existing.prompt_version = settings.summary_prompt_version
            existing.created_at = utcnow()
        await session.commit()

    yield {"type": "summary", "content": content, "cached": False}

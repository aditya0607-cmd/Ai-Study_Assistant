from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import SessionLocal, get_session
from app.llm.client import LLMClient, get_llm_client
from app.llm.prompts import EXPLAIN_SYSTEM, untrusted_block
from app.models.entities import Document, Summary
from app.schemas.study import ExplainRequest, SummaryOut, SummaryRequest
from app.services.retrieval import SearchHit, search_chunks
from app.services.streaming import SSE_HEADERS, sse_event
from app.services.summary import (
    DocumentNotReadyError,
    load_for_summary,
    summary_events,
)

router = APIRouter(tags=["study"])


def _summary_out(summary: Summary, *, cached: bool) -> SummaryOut:
    return SummaryOut(
        document_id=summary.document_id,
        content=summary.content,
        model=summary.model,
        created_at=summary.created_at,
        cached=cached,
    )


@router.get("/documents/{document_id}/summary", response_model=SummaryOut)
async def get_summary(
    document_id: int, session: AsyncSession = Depends(get_session)
) -> SummaryOut:
    summary = (
        await session.execute(select(Summary).where(Summary.document_id == document_id))
    ).scalar_one_or_none()
    if summary is None:
        raise HTTPException(status_code=404, detail="No summary has been generated yet.")
    return _summary_out(summary, cached=True)


@router.post("/documents/{document_id}/summary", response_model=SummaryOut)
async def create_summary(
    document_id: int,
    body: SummaryRequest,
    client: LLMClient = Depends(get_llm_client),
) -> SummaryOut:
    try:
        async with SessionLocal() as session:
            prepared = await load_for_summary(
                session, document_id, force=body.force
            )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DocumentNotReadyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    content = ""
    try:
        async for event in summary_events(
            prepared,
            client=client,
            session_factory=SessionLocal,
            force=body.force,
        ):
            if event["type"] == "summary":
                content = str(event["content"])
    except Exception as exc:  # noqa: BLE001 - surfaced as a clean API error
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    async with SessionLocal() as session:
        summary = (
            await session.execute(
                select(Summary).where(Summary.document_id == document_id)
            )
        ).scalar_one()
        return _summary_out(summary, cached=False)


@router.get("/documents/{document_id}/summary/stream")
async def stream_summary(
    document_id: int,
    force: bool = Query(default=False),
    client: LLMClient = Depends(get_llm_client),
) -> StreamingResponse:
    try:
        async with SessionLocal() as session:
            prepared = await load_for_summary(session, document_id, force=force)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DocumentNotReadyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    async def events() -> AsyncIterator[str]:
        try:
            async for event in summary_events(
                prepared,
                client=client,
                session_factory=SessionLocal,
                force=force,
            ):
                if event["type"] == "status":
                    yield sse_event({"message": event["message"]}, event="status")
                elif event["type"] == "delta":
                    yield sse_event({"text": event["text"]}, event="delta")
                elif event["type"] == "summary":
                    yield sse_event(
                        {"content": event["content"], "cached": event["cached"]},
                        event="summary",
                    )
            yield sse_event({}, event="done")
        except Exception as exc:  # noqa: BLE001 - delivered as an SSE error
            yield sse_event({"detail": str(exc) or "Summary failed."}, event="error")

    return StreamingResponse(
        events(), media_type="text/event-stream", headers=SSE_HEADERS
    )


@router.post("/study/explain")
async def explain(
    body: ExplainRequest,
    client: LLMClient = Depends(get_llm_client),
) -> StreamingResponse:
    settings = get_settings()
    async with SessionLocal() as session:
        if body.document_id is not None:
            document = await session.get(Document, body.document_id)
            if document is None:
                raise HTTPException(status_code=404, detail="Document not found.")
            if document.status != "ready":
                raise HTTPException(
                    status_code=409,
                    detail="This document is still being indexed.",
                )
        hits = await search_chunks(
            session,
            client,
            body.topic,
            document_id=body.document_id,
            top_k=settings.retrieval_top_k,
        )
    if not hits:
        raise HTTPException(
            status_code=404,
            detail="No indexed material matches this topic yet. Upload a document first.",
        )

    citations = _citations(hits)
    excerpts = untrusted_block(
        "retrieved excerpts",
        "\n\n---\n\n".join(f"[{hit.locator}] {hit.text}" for hit in hits),
    )
    style_hint = {
        "beginner": "The student is new to this topic. Use plain language.",
        "exam-ready": "The student is preparing for an exam. Be precise and structured.",
        "deep-dive": "The student wants depth. Cover mechanisms and edge cases.",
    }[body.style]
    messages = [
        {
            "role": "system",
            "content": f"{EXPLAIN_SYSTEM}\nStyle: {style_hint}",
        },
        {"role": "system", "content": excerpts},
        {
            "role": "user",
            "content": f"Explain this topic: {body.topic}",
        },
    ]

    async def events() -> AsyncIterator[str]:
        yield sse_event({"citations": citations}, event="sources")
        produced = False
        try:
            async for delta in client.stream(
                messages,
                model="fast",
                temperature=0.35,
                max_tokens=settings.explain_max_tokens,
                kind="explain",
            ):
                produced = True
                yield sse_event({"text": delta}, event="delta")
            if produced:
                yield sse_event({}, event="done")
            else:
                yield sse_event(
                    {
                        "detail": (
                            "The model produced no visible explanation. "
                            "Try again with a more specific topic."
                        )
                    },
                    event="error",
                )
        except Exception as exc:  # noqa: BLE001
            yield sse_event({"detail": str(exc) or "Explanation failed."}, event="error")

    return StreamingResponse(
        events(), media_type="text/event-stream", headers=SSE_HEADERS
    )


def _citations(hits: list[SearchHit]) -> list[dict[str, object]]:
    seen: set[tuple[int, str]] = set()
    citations: list[dict[str, object]] = []
    for hit in hits:
        key = (hit.document_id, hit.locator)
        if key in seen:
            continue
        seen.add(key)
        citations.append(hit.as_citation())
    return citations

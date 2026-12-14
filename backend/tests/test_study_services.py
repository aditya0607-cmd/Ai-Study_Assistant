from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import Base
from app.llm.client import EmbeddingResult
from app.models.entities import Chunk, Conversation, Document, Message, Summary
from app.services.chat import chat_events
from app.services.retrieval import search_chunks
from app.services.summary import load_for_summary, summary_events


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


class FakeLLM:
    def __init__(self) -> None:
        self.chat_calls: list[dict[str, Any]] = []

    async def embed(self, texts, *, input_type="passage", kind="embedding"):
        return EmbeddingResult(
            vectors=[[1.0, 0.0, 0.0] for _ in texts],
            model="fake",
            dimensions=3,
            latency_ms=1,
        )

    async def chat(self, messages, **kwargs):
        self.chat_calls.append({"messages": messages, **kwargs})
        return SimpleNamespace(text="PART NOTES")

    async def stream(self, messages, **kwargs):
        for piece in ("Final ", "summary."):
            yield piece


async def seed_document(session_factory, vectors: list[list[float]]) -> int:
    async with session_factory() as session:
        document = Document(
            original_name="cells.pdf",
            stored_name="cells.pdf",
            file_hash="hash1",
            file_type="pdf",
            status="ready",
            page_count=2,
            char_count=100,
        )
        session.add(document)
        await session.flush()
        for index, vector in enumerate(vectors):
            array = np.asarray(vector, dtype=np.float32)
            session.add(
                Chunk(
                    document_id=document.id,
                    chunk_index=index,
                    text=f"chunk {index} text about cells",
                    token_count=6,
                    locator=f"p. {index + 1}",
                    page_start=index + 1,
                    page_end=index + 1,
                    embedding=array.tobytes(),
                    embedding_dim=3,
                )
            )
        await session.commit()
        return document.id


@pytest.mark.asyncio
async def test_search_orders_by_cosine_and_filters_document(session_factory) -> None:
    document_id = await seed_document(
        session_factory, [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    )
    async with session_factory() as session:
        hits = await search_chunks(
            session,
            FakeLLM(),
            "cells",
            document_id=document_id,
            top_k=5,
            min_score=0.0,
        )
    assert len(hits) == 2
    assert hits[0].chunk_id < hits[1].chunk_id
    assert hits[0].score > hits[1].score
    assert hits[0].locator == "p. 1"


@pytest.mark.asyncio
async def test_search_returns_empty_without_embeddings(session_factory) -> None:
    async with session_factory() as session:
        hits = await search_chunks(session, FakeLLM(), "anything")
    assert hits == []


@pytest.mark.asyncio
async def test_summary_is_generated_then_cached(session_factory) -> None:
    document_id = await seed_document(session_factory, [[1.0, 0.0, 0.0]])
    client = FakeLLM()
    async with session_factory() as session:
        prepared = await load_for_summary(session, document_id)

    events = [
        event
        async for event in summary_events(
            prepared, client=client, session_factory=session_factory
        )
    ]
    text = "".join(str(event["text"]) for event in events if event["type"] == "delta")
    assert text == "Final summary."
    assert any(event["type"] == "summary" for event in events)

    async with session_factory() as session:
        summary = (await session.execute(Summary.__table__.select())).first()
        assert summary is not None
        assert summary.content == "Final summary."

    async with session_factory() as session:
        prepared = await load_for_summary(session, document_id)
    cached_events = [
        event
        async for event in summary_events(
            prepared, client=client, session_factory=session_factory
        )
    ]
    assert cached_events == [
        {"type": "summary", "content": "Final summary.", "cached": True}
    ]
    assert client.chat_calls == []


@pytest.mark.asyncio
async def test_summary_uses_map_reduce_for_long_documents(
    session_factory, monkeypatch
) -> None:
    document_id = await seed_document(
        session_factory, [[1.0, 0.0, 0.0], [1.0, 0.0, 0.0], [1.0, 0.0, 0.0]]
    )
    from app.services import summary as summary_module

    prepared = None
    monkeypatch.setattr(summary_module.get_settings(), "summary_map_threshold_tokens", 1)
    monkeypatch.setattr(summary_module.get_settings(), "summary_map_batch_tokens", 8)
    async with session_factory() as session:
        prepared = await load_for_summary(session, document_id)
    client = FakeLLM()
    events = [
        event
        async for event in summary_events(
            prepared, client=client, session_factory=session_factory, force=True
        )
    ]
    assert any(event["type"] == "status" for event in events)
    assert client.chat_calls  # map phase ran
    assert all(call["model"] == "fast" for call in client.chat_calls)


@pytest.mark.asyncio
async def test_chat_saves_messages_with_citations(session_factory) -> None:
    document_id = await seed_document(session_factory, [[1.0, 0.0, 0.0]])
    async with session_factory() as session:
        conversation = Conversation(document_id=document_id, title="New chat")
        session.add(conversation)
        await session.commit()
        conversation_id = conversation.id

    client = FakeLLM()
    events = [
        event
        async for event in chat_events(
            conversation_id,
            "What is a cell?",
            session_factory=session_factory,
            client=client,
        )
    ]
    assert events[0]["type"] == "user_message"
    assert events[1]["type"] == "sources"
    assert events[1]["citations"]
    assert events[-1]["type"] == "done"
    assert events[-1]["message"]["content"] == "Final summary."

    async with session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.title == "What is a cell?"
        messages = (await session.execute(Message.__table__.select())).all()
        assert [row.role for row in messages] == ["user", "assistant"]
        assert messages[1].citations[0]["document_name"] == "cells.pdf"


@pytest.mark.asyncio
async def test_message_out_serializes_saved_messages(session_factory) -> None:
    from app.schemas.study import MessageOut

    async with session_factory() as session:
        conversation = Conversation(title="Saved chat")
        session.add(conversation)
        await session.flush()
        message = Message(
            conversation_id=conversation.id,
            role="assistant",
            content="Cells have membranes.",
            citations=[
                {
                    "document_id": 1,
                    "document_name": "cells.pdf",
                    "locator": "p. 1",
                    "page": 1,
                    "snippet": "The cell membrane",
                    "score": 0.9,
                }
            ],
        )
        session.add(message)
        await session.commit()
        await session.refresh(message)

    out = MessageOut.model_validate(message)
    assert out.role == "assistant"
    assert out.citations[0].locator == "p. 1"

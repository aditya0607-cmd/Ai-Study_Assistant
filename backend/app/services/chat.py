"""Document chat: retrieval-grounded answers with saved history."""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.llm.client import LLMClient
from app.llm.prompts import CHAT_SYSTEM, untrusted_block
from app.models.entities import Conversation, Message, utcnow
from app.services.retrieval import SearchHit, search_chunks


def _dedupe_citations(hits: list[SearchHit]) -> list[dict[str, object]]:
    seen: set[tuple[int, str]] = set()
    citations: list[dict[str, object]] = []
    for hit in hits:
        key = (hit.document_id, hit.locator)
        if key in seen:
            continue
        seen.add(key)
        citations.append(hit.as_citation())
    return citations


def _excerpts(hits: list[SearchHit]) -> str:
    if not hits:
        return "No relevant excerpts were found in the library for this question."
    parts = [f"[{hit.locator}] ({hit.document_name})\n{hit.text}" for hit in hits]
    return untrusted_block("retrieved excerpts", "\n\n---\n\n".join(parts))


async def list_conversations(
    session: AsyncSession,
) -> list[tuple[Conversation, int]]:
    counts = (
        select(
            Message.conversation_id,
            func.count(Message.id).label("message_count"),
        )
        .group_by(Message.conversation_id)
        .subquery()
    )
    rows = (
        await session.execute(
            select(Conversation, func.coalesce(counts.c.message_count, 0))
            .outerjoin(counts, counts.c.conversation_id == Conversation.id)
            .order_by(Conversation.updated_at.desc())
        )
    ).all()
    return [(conversation, int(count)) for conversation, count in rows]


async def message_count(session: AsyncSession, conversation_id: int) -> int:
    return int(
        (
            await session.execute(
                select(func.count(Message.id)).where(
                    Message.conversation_id == conversation_id
                )
            )
        ).scalar_one()
    )


async def chat_events(
    conversation_id: int,
    content: str,
    *,
    session_factory,
    client: LLMClient,
) -> AsyncIterator[dict[str, object]]:
    settings = get_settings()
    async with session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None:
            raise LookupError("Conversation not found.")
        document_id = conversation.document_id

        history = list(
            (
                await session.execute(
                    select(Message)
                    .where(Message.conversation_id == conversation_id)
                    .order_by(Message.id.desc())
                    .limit(settings.chat_history_limit)
                )
            )
            .scalars()
            .all()
        )
        history.reverse()

        user_message = Message(
            conversation_id=conversation_id, role="user", content=content
        )
        session.add(user_message)
        if conversation.title in ("New chat", "", None):
            conversation.title = content[: settings.title_max_chars]
        conversation.updated_at = utcnow()
        await session.commit()
        await session.refresh(user_message)
        user_payload = {
            "id": user_message.id,
            "role": "user",
            "content": user_message.content,
            "citations": [],
            "created_at": user_message.created_at.isoformat(),
        }

    yield {"type": "user_message", "message": user_payload}

    async with session_factory() as session:
        hits = await search_chunks(
            session,
            client,
            content,
            document_id=document_id,
        )
    citations = _dedupe_citations(hits)
    yield {"type": "sources", "citations": citations}

    messages: list[dict[str, str]] = [
        {"role": "system", "content": CHAT_SYSTEM},
        {
            "role": "system",
            "content": _excerpts(hits),
        },
    ]
    for message in history:
        if message.role in {"user", "assistant"}:
            messages.append({"role": message.role, "content": message.content})
    messages.append({"role": "user", "content": content})

    answer = ""
    async for delta in client.stream(
        messages, model="main", temperature=0.3, kind="chat"
    ):
        answer += delta
        yield {"type": "delta", "text": delta}

    if not answer.strip():
        raise ValueError("The model returned an empty answer. Try again.")

    async with session_factory() as session:
        assistant = Message(
            conversation_id=conversation_id,
            role="assistant",
            content=answer,
            citations=citations,
        )
        session.add(assistant)
        conversation = await session.get(Conversation, conversation_id)
        if conversation is not None:
            conversation.updated_at = utcnow()
        await session.commit()
        await session.refresh(assistant)
        assistant_payload = {
            "id": assistant.id,
            "role": "assistant",
            "content": assistant.content,
            "citations": assistant.citations,
            "created_at": assistant.created_at.isoformat(),
        }

    yield {"type": "done", "message": assistant_payload}

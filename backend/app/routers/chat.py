from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal, get_session
from app.llm.client import LLMClient, get_llm_client
from app.models.entities import Conversation, Document, Message
from app.schemas.study import (
    ChatMessageRequest,
    ConversationCreate,
    ConversationDetail,
    ConversationListResponse,
    ConversationOut,
    MessageOut,
)
from app.services.chat import chat_events, list_conversations, message_count
from app.services.streaming import SSE_HEADERS, sse_event

router = APIRouter(prefix="/conversations", tags=["chat"])


@router.post("", response_model=ConversationDetail, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: ConversationCreate, session: AsyncSession = Depends(get_session)
) -> ConversationDetail:
    if body.document_id is not None:
        document = await session.get(Document, body.document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Document not found.")
    conversation = Conversation(
        document_id=body.document_id,
        title=(body.title or "New chat")[:120],
    )
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    return ConversationDetail(
        id=conversation.id,
        document_id=conversation.document_id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        message_count=0,
        messages=[],
    )


@router.get("", response_model=ConversationListResponse)
async def get_conversations(
    session: AsyncSession = Depends(get_session),
) -> ConversationListResponse:
    rows = await list_conversations(session)
    return ConversationListResponse(
        conversations=[
            ConversationOut(
                id=conversation.id,
                document_id=conversation.document_id,
                title=conversation.title,
                created_at=conversation.created_at,
                updated_at=conversation.updated_at,
                message_count=count,
            )
            for conversation, count in rows
        ]
    )


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: int, session: AsyncSession = Depends(get_session)
) -> ConversationDetail:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    messages = list(
        (
            await session.execute(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.id)
            )
        )
        .scalars()
        .all()
    )
    return ConversationDetail(
        id=conversation.id,
        document_id=conversation.document_id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        message_count=await message_count(session, conversation_id),
        messages=[MessageOut.model_validate(message) for message in messages],
    )


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: int, session: AsyncSession = Depends(get_session)
) -> Response:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    await session.delete(conversation)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{conversation_id}/messages")
async def send_message(
    conversation_id: int,
    body: ChatMessageRequest,
    client: LLMClient = Depends(get_llm_client),
) -> StreamingResponse:
    async with SessionLocal() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        if conversation.document_id is not None:
            document = await session.get(Document, conversation.document_id)
            if document is not None and document.status != "ready":
                raise HTTPException(
                    status_code=409,
                    detail="This document is still being indexed. Try again shortly.",
                )

    async def events() -> AsyncIterator[str]:
        try:
            async for event in chat_events(
                conversation_id,
                body.content,
                session_factory=SessionLocal,
                client=client,
            ):
                if event["type"] == "user_message":
                    yield sse_event(event["message"], event="user")
                elif event["type"] == "sources":
                    yield sse_event({"citations": event["citations"]}, event="sources")
                elif event["type"] == "delta":
                    yield sse_event({"text": event["text"]}, event="delta")
                elif event["type"] == "done":
                    yield sse_event(event["message"], event="done")
        except Exception as exc:  # noqa: BLE001 - delivered as an SSE error
            yield sse_event({"detail": str(exc) or "Chat failed."}, event="error")

    return StreamingResponse(
        events(), media_type="text/event-stream", headers=SSE_HEADERS
    )

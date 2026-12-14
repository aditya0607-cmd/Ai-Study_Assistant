from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Citation(BaseModel):
    document_id: int
    document_name: str
    locator: str
    page: int | None = None
    snippet: str
    score: float | None = None


class SummaryRequest(BaseModel):
    force: bool = False


class SummaryOut(BaseModel):
    document_id: int
    content: str
    model: str
    created_at: datetime
    cached: bool = True


class ExplainRequest(BaseModel):
    topic: str = Field(min_length=2, max_length=500)
    style: Literal["beginner", "exam-ready", "deep-dive"] = "beginner"
    document_id: int | None = None


class ConversationCreate(BaseModel):
    document_id: int | None = None
    title: str | None = Field(default=None, max_length=120)


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    citations: list[Citation] = []
    created_at: datetime


class ConversationOut(BaseModel):
    id: int
    document_id: int | None
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class ConversationDetail(ConversationOut):
    messages: list[MessageOut] = []


class ConversationListResponse(BaseModel):
    conversations: list[ConversationOut]


class ChatMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


class ChatMessageResponse(BaseModel):
    user_message: MessageOut
    assistant_message: MessageOut

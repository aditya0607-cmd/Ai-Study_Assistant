from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Difficulty = Literal["easy", "medium", "hard"]
Rating = Literal["strong", "partial", "weak"]


class VivaCreate(BaseModel):
    document_id: int | None = None
    topic: str | None = Field(default=None, max_length=200)
    difficulty: Difficulty = "medium"


class VivaQuestionOut(BaseModel):
    turn_id: int
    ordinal: int
    question: str
    topic: str
    difficulty: Difficulty
    source_locator: str | None = None
    hint_used: bool = False


class VivaSessionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int | None
    source_document_name: str | None
    topic: str | None
    difficulty: str
    current_difficulty: str
    status: str
    turn_count: int
    started_at: datetime
    ended_at: datetime | None = None


class VivaSessionOut(VivaSessionSummary):
    question: VivaQuestionOut | None = None
    max_turns: int = 20


class VivaTurnOut(BaseModel):
    id: int
    ordinal: int
    question: str
    topic: str
    difficulty: str
    answer_text: str | None = None
    rating: str | None = None
    feedback: str | None = None
    gap: str | None = None
    hint_used: bool = False
    hint: str | None = None
    source_locator: str | None = None
    answered_at: datetime | None = None


class VivaSessionDetail(VivaSessionSummary):
    turns: list[VivaTurnOut] = []
    report: dict[str, object] | None = None


class VivaListResponse(BaseModel):
    sessions: list[VivaSessionSummary]


class VivaAnswerRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=8000)


class VivaFeedbackOut(BaseModel):
    rating: Rating
    feedback: str
    gap: str


class VivaAnswerResponse(BaseModel):
    feedback: VivaFeedbackOut
    next_question: VivaQuestionOut | None = None
    session_status: str
    report: dict[str, object] | None = None


class VivaHintResponse(BaseModel):
    hint: str
    hint_used: bool = True


class VivaSkipResponse(BaseModel):
    next_question: VivaQuestionOut | None = None
    session_status: str
    report: dict[str, object] | None = None


class VivaReportResponse(BaseModel):
    session_status: str
    report: dict[str, object]

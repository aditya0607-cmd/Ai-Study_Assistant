"""Adaptive viva sessions: one question at a time, then a final report."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.llm.client import LLMClient
from app.llm.prompts import (
    VIVA_GRADE_SYSTEM,
    VIVA_QUESTION_SYSTEM,
    VIVA_REPORT_SYSTEM,
    untrusted_block,
)
from app.models.entities import Document, VivaSession, VivaTurn, utcnow
from app.services.quiz import build_quiz_context

Difficulty = Literal["easy", "medium", "hard"]


class VivaError(ValueError):
    pass


class VivaQuestionDraft(BaseModel):
    question: str = Field(min_length=5)
    expected_answer: str = Field(min_length=1)
    rubric: str = Field(min_length=1)
    topic: str = "General"
    source_locator: str | None = None
    difficulty: Difficulty = "medium"
    hint: str = Field(min_length=3)


class VivaGrade(BaseModel):
    rating: Literal["strong", "partial", "weak"]
    feedback: str
    gap: str
    next_difficulty: Difficulty


class VivaReport(BaseModel):
    overall: str
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    topics_to_review: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)


async def create_session(
    session: AsyncSession,
    client: LLMClient,
    *,
    document_id: int | None,
    topic: str | None,
    difficulty: str,
) -> tuple[VivaSession, VivaTurn]:
    document_name = None
    if document_id is not None:
        document = await session.get(Document, document_id)
        if document is None:
            raise LookupError("Document not found.")
        if document.status != "ready":
            raise VivaError("This document is still being indexed. Try again shortly.")
        document_name = document.original_name
    viva = VivaSession(
        document_id=document_id,
        source_document_name=document_name,
        topic=topic,
        difficulty=difficulty,
        current_difficulty=difficulty,
        status="active",
        turn_count=0,
    )
    session.add(viva)
    await session.flush()
    await session.commit()
    try:
        turn = await _next_question(session, client, viva, exclude=[])
    except Exception:
        # Do not leave an empty active session behind if the first question
        # could not be generated.
        await session.delete(viva)
        await session.commit()
        raise
    return viva, turn


async def _next_question(
    session: AsyncSession,
    client: LLMClient,
    viva: VivaSession,
    *,
    exclude: list[str],
) -> VivaTurn:
    context = await build_quiz_context(
        session,
        document_id=viva.document_id,
        topic=viva.topic,
        focus_locators=None,
    )
    previous = exclude[-10:]
    instructions = (
        f"Ask one {viva.current_difficulty} question about "
        f"{viva.topic or 'the supplied material'}.\n"
        "The student will answer aloud, so keep the question focused."
    )
    if previous:
        instructions += "\nDo not repeat these earlier questions:\n" + "\n".join(
            f"- {prompt[:200]}" for prompt in previous
        )
    messages = [
        {"role": "system", "content": VIVA_QUESTION_SYSTEM},
        {"role": "system", "content": context.text},
        {"role": "user", "content": instructions},
    ]
    draft = await client.json(
        messages,
        VivaQuestionDraft,
        model="fast",
        temperature=0.5,
        max_tokens=1200,
        kind="viva:question",
    )
    assert isinstance(draft, VivaQuestionDraft)
    ordinal = (
        int(
            (
                await session.execute(
                    select(VivaTurn.ordinal)
                    .where(VivaTurn.session_id == viva.id)
                    .order_by(VivaTurn.ordinal.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            or 0
        )
        + 1
    )
    turn = VivaTurn(
        session_id=viva.id,
        ordinal=ordinal,
        question=draft.question,
        expected_answer=draft.expected_answer,
        rubric=draft.rubric,
        topic=draft.topic,
        source_locator=draft.source_locator,
        difficulty=draft.difficulty,
        hint=draft.hint,
    )
    session.add(turn)
    await session.commit()
    await session.refresh(turn)
    return turn


async def current_turn(session: AsyncSession, viva_id: int) -> VivaTurn | None:
    return (
        await session.execute(
            select(VivaTurn)
            .where(VivaTurn.session_id == viva_id, VivaTurn.rating.is_(None))
            .order_by(VivaTurn.ordinal.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def answer_session(
    session: AsyncSession,
    client: LLMClient,
    viva_id: int,
    answer: str,
) -> tuple[VivaTurn, VivaTurn | None, dict[str, object] | None]:
    settings = get_settings()
    viva = await session.get(VivaSession, viva_id)
    if viva is None:
        raise LookupError("Viva session not found.")
    if viva.status != "active":
        raise VivaError("This viva session has already ended.")
    turn = await current_turn(session, viva_id)
    if turn is None:
        raise VivaError("There is no question waiting for an answer.")

    messages = [
        {"role": "system", "content": VIVA_GRADE_SYSTEM},
        {
            "role": "user",
            "content": (
                f"Question: {turn.question}\n"
                f"Expected answer: {turn.expected_answer}\n"
                f"Rubric: {turn.rubric}\n"
                f"Difficulty: {turn.difficulty}\n\n"
                + untrusted_block("student answer", answer)
            ),
        },
    ]
    grade = await client.json(
        messages,
        VivaGrade,
        model="fast",
        temperature=0.1,
        max_tokens=700,
        kind="viva:grade",
    )
    assert isinstance(grade, VivaGrade)

    turn.answer_text = answer
    turn.rating = grade.rating
    turn.feedback = grade.feedback.strip()[:1000]
    turn.gap = grade.gap.strip()[:600]
    turn.answered_at = utcnow()
    viva.turn_count += 1
    viva.current_difficulty = grade.next_difficulty

    next_turn: VivaTurn | None = None
    report: dict[str, object] | None = None
    if viva.turn_count >= settings.viva_max_turns:
        report = await _finish(session, client, viva)
    else:
        await session.commit()
        prompts = await _all_questions(session, viva_id)
        next_turn = await _next_question(session, client, viva, exclude=prompts)
    await session.refresh(turn)
    return turn, next_turn, report


async def skip_question(
    session: AsyncSession,
    client: LLMClient,
    viva_id: int,
) -> tuple[VivaTurn | None, dict[str, object] | None]:
    settings = get_settings()
    viva = await session.get(VivaSession, viva_id)
    if viva is None:
        raise LookupError("Viva session not found.")
    if viva.status != "active":
        raise VivaError("This viva session has already ended.")
    turn = await current_turn(session, viva_id)
    if turn is None:
        raise VivaError("There is no question to skip.")
    turn.answer_text = ""
    turn.rating = "weak"
    turn.feedback = "Question skipped."
    turn.gap = f"Review {turn.topic}."
    turn.answered_at = utcnow()
    viva.turn_count += 1
    viva.current_difficulty = "easy"

    next_turn: VivaTurn | None = None
    report: dict[str, object] | None = None
    if viva.turn_count >= settings.viva_max_turns:
        report = await _finish(session, client, viva)
    else:
        await session.commit()
        prompts = await _all_questions(session, viva_id)
        next_turn = await _next_question(session, client, viva, exclude=prompts)
    return next_turn, report


async def hint_for_session(session: AsyncSession, viva_id: int) -> str:
    viva = await session.get(VivaSession, viva_id)
    if viva is None:
        raise LookupError("Viva session not found.")
    if viva.status != "active":
        raise VivaError("This viva session has already ended.")
    turn = await current_turn(session, viva_id)
    if turn is None:
        raise VivaError("There is no active question.")
    if not turn.hint:
        raise VivaError("No hint is available for this question.")
    turn.hint_used = True
    await session.commit()
    return turn.hint


async def end_session(
    session: AsyncSession, client: LLMClient, viva_id: int
) -> dict[str, object]:
    viva = await session.get(VivaSession, viva_id)
    if viva is None:
        raise LookupError("Viva session not found.")
    if viva.status != "active":
        if viva.report:
            return viva.report
        raise VivaError("This viva session has already ended.")
    return await _finish(session, client, viva)


async def _finish(
    session: AsyncSession, client: LLMClient, viva: VivaSession
) -> dict[str, object]:
    turns = list(
        (
            await session.execute(
                select(VivaTurn)
                .where(VivaTurn.session_id == viva.id)
                .order_by(VivaTurn.ordinal)
            )
        )
        .scalars()
        .all()
    )
    answered = [turn for turn in turns if turn.rating]
    if answered:
        transcript = "\n\n".join(
            f"Q{turn.ordinal} ({turn.difficulty}) [{turn.topic}]: {turn.question}\n"
            f"Rating: {turn.rating}\nFeedback: {turn.feedback or ''}\n"
            f"Gap: {turn.gap or ''}"
            for turn in answered
        )
        report_model = await client.json(
            [
                {"role": "system", "content": VIVA_REPORT_SYSTEM},
                {
                    "role": "user",
                    "content": untrusted_block("viva transcript", transcript),
                },
            ],
            VivaReport,
            model="fast",
            temperature=0.2,
            max_tokens=1200,
            kind="viva:report",
        )
        assert isinstance(report_model, VivaReport)
        report = report_model.model_dump()
    else:
        report = {
            "overall": "The session ended before any answers were recorded.",
            "strengths": [],
            "gaps": ["No answers to assess yet."],
            "topics_to_review": [viva.topic] if viva.topic else [],
            "next_steps": ["Start a new viva and answer at least a few questions."],
        }
    viva.report = report
    viva.status = "completed"
    viva.ended_at = utcnow()
    await session.commit()
    return report


async def _all_questions(session: AsyncSession, viva_id: int) -> list[str]:
    return list(
        (
            await session.execute(
                select(VivaTurn.question)
                .where(VivaTurn.session_id == viva_id)
                .order_by(VivaTurn.ordinal)
            )
        )
        .scalars()
        .all()
    )

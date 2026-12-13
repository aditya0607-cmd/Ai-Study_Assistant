"""Quiz generation, grading, and retry logic."""

from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.llm.client import LLMClient
from app.llm.prompts import (
    QUIZ_GRADE_SYSTEM,
    QUIZ_SYSTEM,
    untrusted_block,
)
from app.models.entities import (
    Chunk,
    Document,
    Quiz,
    QuizAnswer,
    QuizQuestion,
    utcnow,
)
from app.schemas.quiz import QuizDraftPayload, QuizDraftQuestion


class QuizError(ValueError):
    pass


class ShortAnswerGrade(BaseModel):
    awarded_points: float = Field(ge=0)
    max_points: float = Field(gt=0)
    is_correct: bool
    feedback: str = ""


@dataclass
class QuizContext:
    text: str
    document_name: str | None


async def build_quiz_context(
    session: AsyncSession,
    *,
    document_id: int | None,
    topic: str | None,
    focus_locators: list[str] | None = None,
) -> QuizContext:
    settings = get_settings()
    statement = (
        select(Chunk, Document.original_name)
        .join(Document, Document.id == Chunk.document_id)
        .where(Document.status == "ready")
    )
    if document_id is not None:
        statement = statement.where(Chunk.document_id == document_id)
    statement = statement.order_by(Chunk.document_id, Chunk.chunk_index)
    rows = (await session.execute(statement)).all()
    if not rows:
        raise QuizError(
            "No indexed documents are available. Upload and index a document first."
        )

    document_name = rows[0][1] if document_id is not None else None
    selected = [(chunk, name) for chunk, name in rows]
    if focus_locators:
        focused = [row for row in selected if row[0].locator in focus_locators]
        if focused:
            selected = focused
    elif topic:
        words = [word for word in re.findall(r"[A-Za-z]{4,}", topic)][:6]
        if words:
            matched = [
                row
                for row in selected
                if any(word.lower() in row[0].text.lower() for word in words)
            ]
            selected = matched or selected

    budget = settings.quiz_context_tokens
    chosen: list[tuple[Chunk, str]] = []
    used = 0
    for chunk, name in selected:
        tokens = chunk.token_count or max(1, len(chunk.text) // 4)
        if chosen and used + tokens > budget:
            break
        chosen.append((chunk, name))
        used += tokens
    if not chosen:
        chosen = selected[:3]

    parts = [f"[{chunk.locator}] ({name})\n{chunk.text}" for chunk, name in chosen]
    return QuizContext(
        text=untrusted_block("quiz source material", "\n\n---\n\n".join(parts)),
        document_name=document_name,
    )


async def generate_questions(
    client: LLMClient,
    context: QuizContext,
    *,
    count: int,
    difficulty: str,
    types: list[str],
    topic: str | None,
    exclude_prompts: list[str] | None = None,
) -> list[QuizDraftQuestion]:
    type_names = {
        "mcq": "multiple choice",
        "true_false": "true/false",
        "short_answer": "short answer",
    }
    instructions = (
        f"Create {count} questions.\n"
        f"Allowed types: {', '.join(type_names[t] for t in types)}.\n"
        f"Difficulty: {difficulty}.\n"
        f"Topic focus: {topic or 'the most important ideas in the material'}.\n"
        "Mix the allowed types where sensible."
    )
    if exclude_prompts:
        instructions += (
            "\nDo not reuse or lightly reword these questions:\n"
            + "\n".join(f"- {prompt[:200]}" for prompt in exclude_prompts[:12])
        )
    messages = [
        {"role": "system", "content": QUIZ_SYSTEM},
        {"role": "system", "content": context.text},
        {"role": "user", "content": instructions},
    ]
    payload = await client.json(
        messages,
        QuizDraftPayload,
        model="fast",
        temperature=0.5,
        max_tokens=4000,
        kind="quiz:generate",
    )
    assert isinstance(payload, QuizDraftPayload)
    questions = [
        question for question in payload.questions if question.question_type in types
    ]
    if not questions:
        raise QuizError("The model did not return usable questions. Try again.")
    if len(questions) < 5:
        raise QuizError(
            "The model returned too few questions. Try again or pick more types."
        )
    return questions[:count]


async def create_quiz(
    session: AsyncSession,
    client: LLMClient,
    *,
    document_id: int | None,
    topic: str | None,
    difficulty: str,
    question_count: int,
    types: list[str],
    parent_quiz_id: int | None = None,
    focus_locators: list[str] | None = None,
    exclude_prompts: list[str] | None = None,
) -> Quiz:
    if document_id is not None:
        document = await session.get(Document, document_id)
        if document is None:
            raise LookupError("Document not found.")
        if document.status != "ready":
            raise QuizError("This document is still being indexed. Try again shortly.")

    context = await build_quiz_context(
        session,
        document_id=document_id,
        topic=topic,
        focus_locators=focus_locators,
    )
    drafts = await generate_questions(
        client,
        context,
        count=question_count,
        difficulty=difficulty,
        types=types,
        topic=topic,
        exclude_prompts=exclude_prompts,
    )

    quiz = Quiz(
        document_id=document_id,
        source_document_name=context.document_name,
        topic=topic,
        difficulty=difficulty,
        question_count=len(drafts),
        types=types,
        status="ready",
        parent_quiz_id=parent_quiz_id,
    )
    session.add(quiz)
    await session.flush()
    for ordinal, draft in enumerate(drafts, start=1):
        page = None
        if draft.source_locator:
            match = re.search(r"\d+", draft.source_locator)
            if match:
                page = int(match.group())
        session.add(
            QuizQuestion(
                quiz_id=quiz.id,
                ordinal=ordinal,
                question_type=draft.question_type,
                prompt=draft.prompt,
                options=draft.options,
                correct_answer=draft.correct_answer,
                explanation=draft.explanation,
                rubric=draft.rubric,
                topic=draft.topic,
                source_page=page,
                source_locator=draft.source_locator,
                difficulty=draft.difficulty,
                points=1.0,
            )
        )
    await session.commit()
    await session.refresh(quiz)
    return quiz


def _normalise(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def grade_objective(question: QuizQuestion, user_answer: str) -> tuple[bool, float, str]:
    if not user_answer.strip():
        return (
            False,
            0.0,
            f"No answer submitted. The correct answer was: {question.correct_answer}",
        )
    if _normalise(user_answer) == _normalise(question.correct_answer):
        return True, question.points, "Correct."
    return (
        False,
        0.0,
        f"Not quite. The correct answer was: {question.correct_answer}",
    )


async def grade_short_answer(
    client: LLMClient, question: QuizQuestion, user_answer: str
) -> QuizAnswer:
    if not user_answer.strip():
        return QuizAnswer(
            question_id=question.id,
            user_answer="",
            is_correct=False,
            awarded_points=0.0,
            max_points=question.points,
            feedback="No answer submitted. Review the rubric and try a retry quiz.",
            graded_by="code",
        )
    messages = [
        {"role": "system", "content": QUIZ_GRADE_SYSTEM},
        {
            "role": "user",
            "content": (
                f"Question: {question.prompt}\n"
                f"Rubric: {question.rubric or question.explanation}\n"
                f"Expected answer: {question.correct_answer}\n"
                f"Maximum points: {question.points}\n\n"
                + untrusted_block("student answer", user_answer)
            ),
        },
    ]
    grade = await client.json(
        messages,
        ShortAnswerGrade,
        model="fast",
        temperature=0.0,
        max_tokens=500,
        kind="quiz:grade",
    )
    assert isinstance(grade, ShortAnswerGrade)
    awarded = min(max(grade.awarded_points, 0.0), question.points)
    return QuizAnswer(
        question_id=question.id,
        user_answer=user_answer,
        is_correct=grade.is_correct and awarded >= question.points * 0.6,
        awarded_points=awarded,
        max_points=question.points,
        feedback=grade.feedback.strip()[:1000],
        graded_by="llm",
    )


async def submit_quiz(
    session: AsyncSession,
    client: LLMClient,
    quiz_id: int,
    answers: dict[int, str],
) -> Quiz:
    quiz = await session.get(Quiz, quiz_id)
    if quiz is None:
        raise LookupError("Quiz not found.")
    if quiz.status == "submitted":
        raise QuizError("This quiz has already been submitted.")

    questions = list(
        (
            await session.execute(
                select(QuizQuestion)
                .where(QuizQuestion.quiz_id == quiz_id)
                .order_by(QuizQuestion.ordinal)
            )
        )
        .scalars()
        .all()
    )
    if not questions:
        raise QuizError("This quiz has no questions.")

    awarded_total = 0.0
    points_total = 0.0
    for question in questions:
        user_answer = answers.get(question.id, "")
        if question.question_type == "short_answer":
            answer = await grade_short_answer(client, question, user_answer)
        else:
            correct, awarded, feedback = grade_objective(question, user_answer)
            answer = QuizAnswer(
                question_id=question.id,
                user_answer=user_answer,
                is_correct=correct,
                awarded_points=awarded,
                max_points=question.points,
                feedback=feedback,
                graded_by="code",
            )
        session.add(answer)
        awarded_total += answer.awarded_points
        points_total += question.points

    quiz.score = round((awarded_total / points_total) * 100, 1) if points_total else 0.0
    quiz.status = "submitted"
    quiz.submitted_at = utcnow()
    await session.commit()
    await session.refresh(quiz)
    return quiz


async def prepare_retry(
    session: AsyncSession,
    client: LLMClient,
    quiz_id: int,
    *,
    question_count: int | None = None,
) -> Quiz:
    parent = await session.get(Quiz, quiz_id)
    if parent is None:
        raise LookupError("Quiz not found.")
    if parent.status != "submitted":
        raise QuizError("Submit the quiz before retrying missed questions.")
    rows = (
        await session.execute(
            select(QuizQuestion, QuizAnswer)
            .join(QuizAnswer, QuizAnswer.question_id == QuizQuestion.id)
            .where(
                QuizQuestion.quiz_id == quiz_id,
                QuizAnswer.is_correct.is_(False),
            )
            .order_by(QuizQuestion.ordinal)
        )
    ).all()
    if not rows:
        raise QuizError("You answered everything correctly. Nothing to retry.")

    locators = [question.source_locator for question, _answer in rows if question.source_locator]
    prompts = [question.prompt for question, _answer in rows]
    topics = [question.topic for question, _answer in rows if question.topic]
    topic = topics[0] if topics else parent.topic
    count = question_count or min(max(len(rows), 5), 20)
    return await create_quiz(
        session,
        client,
        document_id=parent.document_id,
        topic=topic,
        difficulty=parent.difficulty,
        question_count=count,
        types=parent.types,
        parent_quiz_id=parent.id,
        focus_locators=locators,
        exclude_prompts=prompts,
    )

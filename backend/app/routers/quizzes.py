from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.llm.client import LLMClient, get_llm_client
from app.models.entities import Quiz, QuizAnswer, QuizQuestion
from app.schemas.quiz import (
    GradedQuestion,
    PublicQuestion,
    QuizCreate,
    QuizListResponse,
    QuizOut,
    QuizResult,
    QuizSubmitRequest,
    QuizSummary,
    RetryRequest,
)
from app.services.quiz import QuizError, create_quiz, prepare_retry, submit_quiz

router = APIRouter(prefix="/quizzes", tags=["quizzes"])


def _summary(quiz: Quiz) -> QuizSummary:
    return QuizSummary.model_validate(quiz)


def _public(question: QuizQuestion) -> PublicQuestion:
    return PublicQuestion(
        id=question.id,
        ordinal=question.ordinal,
        question_type=question.question_type,  # type: ignore[arg-type]
        prompt=question.prompt,
        options=question.options,
        topic=question.topic,
        difficulty=question.difficulty,  # type: ignore[arg-type]
        points=question.points,
        source_locator=question.source_locator,
    )


def _quiz_out(quiz: Quiz, questions: list[QuizQuestion]) -> QuizOut:
    return QuizOut(
        **_summary(quiz).model_dump(),
        questions=[_public(question) for question in questions],
    )


async def _questions(session: AsyncSession, quiz_id: int) -> list[QuizQuestion]:
    return list(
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


@router.post("", response_model=QuizOut, status_code=status.HTTP_201_CREATED)
async def create(
    body: QuizCreate,
    session: AsyncSession = Depends(get_session),
    client: LLMClient = Depends(get_llm_client),
) -> QuizOut:
    try:
        quiz = await create_quiz(
            session,
            client,
            document_id=body.document_id,
            topic=body.topic,
            difficulty=body.difficulty,
            question_count=body.question_count,
            types=list(body.types),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except QuizError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - generation failures are model failures
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    questions = await _questions(session, quiz.id)
    return _quiz_out(quiz, questions)


@router.get("", response_model=QuizListResponse)
async def list_quizzes(
    session: AsyncSession = Depends(get_session),
) -> QuizListResponse:
    quizzes = list(
        (
            await session.execute(select(Quiz).order_by(Quiz.created_at.desc()))
        )
        .scalars()
        .all()
    )
    return QuizListResponse(quizzes=[_summary(quiz) for quiz in quizzes])


@router.get("/{quiz_id}", response_model=QuizOut)
async def get_quiz(
    quiz_id: int, session: AsyncSession = Depends(get_session)
) -> QuizOut:
    quiz = await session.get(Quiz, quiz_id)
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found.")
    return _quiz_out(quiz, await _questions(session, quiz_id))


@router.get("/{quiz_id}/result", response_model=QuizResult)
async def get_result(
    quiz_id: int, session: AsyncSession = Depends(get_session)
) -> QuizResult:
    quiz = await session.get(Quiz, quiz_id)
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found.")
    if quiz.status != "submitted":
        raise HTTPException(
            status_code=409, detail="Submit the quiz to see answers and feedback."
        )
    questions = await _questions(session, quiz_id)
    answers = {
        answer.question_id: answer
        for answer in (
            await session.execute(
                select(QuizAnswer).where(
                    QuizAnswer.question_id.in_([question.id for question in questions])
                )
            )
        )
        .scalars()
        .all()
    }
    graded: list[GradedQuestion] = []
    awarded_total = points_total = 0.0
    correct_count = 0
    for question in questions:
        answer = answers.get(question.id)
        if answer is None:
            continue
        awarded_total += answer.awarded_points
        points_total += question.points
        correct_count += int(answer.is_correct)
        graded.append(
            GradedQuestion(
                **_public(question).model_dump(),
                user_answer=answer.user_answer,
                is_correct=answer.is_correct,
                awarded_points=answer.awarded_points,
                max_points=answer.max_points,
                feedback=answer.feedback,
                correct_answer=question.correct_answer,
                explanation=question.explanation,
                rubric=question.rubric,
                graded_by=answer.graded_by,
            )
        )
    return QuizResult(
        **_summary(quiz).model_dump(),
        questions=graded,
        correct_count=correct_count,
        total_points=round(points_total, 2),
        awarded_points=round(awarded_total, 2),
    )


@router.post("/{quiz_id}/submit", response_model=QuizResult)
async def submit(
    quiz_id: int,
    body: QuizSubmitRequest,
    session: AsyncSession = Depends(get_session),
    client: LLMClient = Depends(get_llm_client),
) -> QuizResult:
    answers = {answer.question_id: answer.answer for answer in body.answers}
    try:
        await submit_quiz(session, client, quiz_id, answers)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except QuizError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - grading failures are model failures
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return await get_result(quiz_id, session)


@router.post("/{quiz_id}/retry", response_model=QuizOut, status_code=201)
async def retry(
    quiz_id: int,
    body: RetryRequest,
    session: AsyncSession = Depends(get_session),
    client: LLMClient = Depends(get_llm_client),
) -> QuizOut:
    try:
        quiz = await prepare_retry(
            session, client, quiz_id, question_count=body.question_count
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except QuizError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    questions = await _questions(session, quiz.id)
    return _quiz_out(quiz, questions)


@router.delete("/{quiz_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_quiz(
    quiz_id: int, session: AsyncSession = Depends(get_session)
) -> Response:
    quiz = await session.get(Quiz, quiz_id)
    if quiz is None:
        raise HTTPException(status_code=404, detail="Quiz not found.")
    await session.delete(quiz)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

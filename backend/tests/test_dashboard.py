from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import Base
from app.models.entities import (
    Document,
    LLMCall,
    Quiz,
    QuizAnswer,
    QuizQuestion,
    VivaSession,
    utcnow,
)
from app.services.dashboard import build_dashboard


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.mark.asyncio
async def test_empty_dashboard_is_all_zeros(session_factory) -> None:
    async with session_factory() as session:
        data = await build_dashboard(session)
    assert data.stats.documents_total == 0
    assert data.stats.average_score is None
    assert data.score_trend == []
    assert data.mastery == []
    assert data.llm_usage.calls == 0


@pytest.mark.asyncio
async def test_dashboard_uses_real_rows(session_factory) -> None:
    now = utcnow()
    async with session_factory() as session:
        document = Document(
            original_name="cells.pdf",
            stored_name="cells.pdf",
            file_hash="f1",
            file_type="pdf",
            status="ready",
        )
        document.created_at = now - timedelta(days=1)
        session.add(document)
        session.add(
            Document(
                original_name="broken.pdf",
                stored_name="broken.pdf",
                file_hash="f2",
                file_type="pdf",
                status="failed",
            )
        )
        await session.flush()

        quiz = Quiz(
            document_id=document.id,
            difficulty="medium",
            question_count=2,
            types=["mcq"],
            status="submitted",
            score=50.0,
            submitted_at=now,
        )
        session.add(quiz)
        await session.flush()
        q1 = QuizQuestion(
            quiz_id=quiz.id,
            ordinal=1,
            question_type="mcq",
            prompt="A?",
            options=["a", "b", "c", "d"],
            correct_answer="a",
            explanation="Because a.",
            topic="Mitosis",
        )
        q2 = QuizQuestion(
            quiz_id=quiz.id,
            ordinal=2,
            question_type="mcq",
            prompt="B?",
            options=["a", "b", "c", "d"],
            correct_answer="b",
            explanation="Because b.",
            topic="Meiosis",
        )
        session.add_all([q1, q2])
        await session.flush()
        session.add_all(
            [
                QuizAnswer(
                    question_id=q1.id,
                    user_answer="a",
                    is_correct=True,
                    awarded_points=1.0,
                    max_points=1.0,
                ),
                QuizAnswer(
                    question_id=q2.id,
                    user_answer="a",
                    is_correct=False,
                    awarded_points=0.0,
                    max_points=1.0,
                ),
                LLMCall(
                    model="main-model",
                    kind="quiz:generate",
                    status="success",
                    latency_ms=500,
                    prompt_tokens=100,
                    completion_tokens=50,
                ),
                LLMCall(
                    model="main-model",
                    kind="quiz:grade",
                    status="error",
                    latency_ms=1500,
                ),
                VivaSession(status="completed", turn_count=3, ended_at=now),
            ]
        )
        await session.commit()

    async with session_factory() as session:
        data = await build_dashboard(session)

    assert data.stats.documents_total == 2
    assert data.stats.documents_ready == 1
    assert data.stats.documents_failed == 1
    assert data.stats.quizzes_submitted == 1
    assert data.stats.average_score == 50.0
    assert data.stats.viva_completed == 1
    assert data.stats.streak_days == 2  # yesterday's upload + today's quiz
    assert [point.score for point in data.score_trend] == [50.0]
    assert {item.topic for item in data.mastery} == {"Mitosis", "Meiosis"}
    meiosis = next(item for item in data.mastery if item.topic == "Meiosis")
    assert meiosis.mastery == 0.0
    assert data.weakest_topics[0].topic == "Meiosis"
    assert data.llm_usage.calls == 2
    assert data.llm_usage.failures == 1
    assert data.llm_usage.prompt_tokens == 100
    assert data.llm_usage.by_model[0].model == "main-model"
    kinds = {item.kind for item in data.recent_activity}
    assert {"document", "quiz", "viva"} <= kinds
    assert isinstance(now, datetime)

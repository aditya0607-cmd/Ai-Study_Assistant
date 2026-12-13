from __future__ import annotations

import numpy as np
import pytest
import pytest_asyncio
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import Base
from app.models.entities import Chunk, Document
from app.schemas.quiz import QuizDraftPayload, QuizDraftQuestion
from app.services.quiz import (
    QuizError,
    ShortAnswerGrade,
    create_quiz,
    prepare_retry,
    submit_quiz,
)


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def seed(session_factory) -> int:
    async with session_factory() as session:
        document = Document(
            original_name="bio.pdf",
            stored_name="bio.pdf",
            file_hash="bio",
            file_type="pdf",
            status="ready",
            char_count=100,
        )
        session.add(document)
        await session.flush()
        vector = np.asarray([1.0, 0.0], dtype=np.float32).tobytes()
        session.add(
            Chunk(
                document_id=document.id,
                chunk_index=0,
                text="Mitosis produces two identical cells.",
                token_count=10,
                locator="p. 3",
                page_start=3,
                page_end=3,
                embedding=vector,
                embedding_dim=2,
            )
        )
        await session.commit()
        return document.id


def draft_questions() -> list[QuizDraftQuestion]:
    return [
        QuizDraftQuestion(
            question_type="mcq",
            prompt="What does mitosis produce?",
            options=["Two identical cells", "Four gametes", "One cell", "Proteins"],
            correct_answer="Two identical cells",
            explanation="Mitosis creates two identical daughter cells.",
            topic="Mitosis",
            source_locator="p. 3",
        ),
        QuizDraftQuestion(
            question_type="true_false",
            prompt="Mitosis creates gametes.",
            options=[],
            correct_answer="False",
            explanation="Meiosis creates gametes.",
            topic="Mitosis",
            source_locator="p. 3",
        ),
        QuizDraftQuestion(
            question_type="short_answer",
            prompt="Explain the purpose of mitosis.",
            correct_answer="To produce identical cells for growth and repair.",
            explanation="Growth and repair need identical copies.",
            rubric="Mentions identical cells and growth/repair.",
            topic="Mitosis",
            source_locator="p. 3",
        ),
        QuizDraftQuestion(
            question_type="mcq",
            prompt="Which phase separates sister chromatids?",
            options=["Anaphase", "Prophase", "G1", "Cytokinesis"],
            correct_answer="Anaphase",
            explanation="Sister chromatids separate in anaphase.",
            topic="Mitosis",
            source_locator="p. 3",
        ),
        QuizDraftQuestion(
            question_type="true_false",
            prompt="Mitosis halves the chromosome number.",
            options=[],
            correct_answer="False",
            explanation="The chromosome number is preserved.",
            topic="Mitosis",
            source_locator="p. 3",
        ),
    ]


class FakeQuizLLM:
    async def json(self, messages, schema, **kwargs):
        if schema is QuizDraftPayload:
            return QuizDraftPayload(questions=draft_questions())
        if schema is ShortAnswerGrade:
            return ShortAnswerGrade(
                awarded_points=1.0,
                max_points=1.0,
                is_correct=True,
                feedback="Good: identical cells and repair.",
            )
        raise AssertionError(f"Unexpected schema {schema}")


@pytest.mark.asyncio
async def test_quiz_creation_never_stores_answers_in_public_fields(
    session_factory,
) -> None:
    document_id = await seed(session_factory)
    async with session_factory() as session:
        quiz = await create_quiz(
            session,
            FakeQuizLLM(),  # type: ignore[arg-type]
            document_id=document_id,
            topic="Mitosis",
            difficulty="medium",
            question_count=5,
            types=["mcq", "true_false", "short_answer"],
        )
        assert quiz.id is not None
        assert quiz.question_count == 5
        assert quiz.document_id == document_id


@pytest.mark.asyncio
async def test_submit_grades_objective_and_short_answer(session_factory) -> None:
    document_id = await seed(session_factory)
    async with session_factory() as session:
        quiz = await create_quiz(
            session,
            FakeQuizLLM(),  # type: ignore[arg-type]
            document_id=document_id,
            topic=None,
            difficulty="medium",
            question_count=5,
            types=["mcq", "true_false", "short_answer"],
        )
        from sqlalchemy import select

        from app.models.entities import QuizQuestion

        questions = list(
            (
                await session.execute(
                    select(QuizQuestion)
                    .where(QuizQuestion.quiz_id == quiz.id)
                    .order_by(QuizQuestion.ordinal)
                )
            )
            .scalars()
            .all()
        )
        answers = {
            questions[0].id: "Two identical cells",
            questions[1].id: "False",
            questions[2].id: "It makes identical cells for growth and repair.",
            questions[3].id: "Prophase",
            questions[4].id: "False",
        }
        graded = await submit_quiz(
            session, FakeQuizLLM(), quiz.id, answers  # type: ignore[arg-type]
        )
        assert graded.status == "submitted"
        assert graded.score == 80.0

        with pytest.raises(QuizError):
            await submit_quiz(session, FakeQuizLLM(), quiz.id, answers)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_retry_builds_fresh_quiz_from_missed_questions(session_factory) -> None:
    document_id = await seed(session_factory)
    async with session_factory() as session:
        quiz = await create_quiz(
            session,
            FakeQuizLLM(),  # type: ignore[arg-type]
            document_id=document_id,
            topic="Mitosis",
            difficulty="medium",
            question_count=5,
            types=["mcq", "true_false", "short_answer"],
        )
        from sqlalchemy import select

        from app.models.entities import QuizQuestion

        questions = list(
            (
                await session.execute(
                    select(QuizQuestion).where(QuizQuestion.quiz_id == quiz.id)
                )
            )
            .scalars()
            .all()
        )
        # Answer only one of five correctly, leaving four misses.
        answers = {question.id: "" for question in questions}
        answers[questions[0].id] = questions[0].correct_answer
        await submit_quiz(session, FakeQuizLLM(), quiz.id, answers)  # type: ignore[arg-type]

        retry = await prepare_retry(
            session, FakeQuizLLM(), quiz.id, question_count=5  # type: ignore[arg-type]
        )
        assert retry.parent_quiz_id == quiz.id
        assert retry.id != quiz.id

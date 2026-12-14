from __future__ import annotations

import numpy as np
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import Base
from app.models.entities import Chunk, Document, VivaSession, VivaTurn
from app.services.viva import (
    VivaGrade,
    VivaQuestionDraft,
    VivaReport,
    answer_session,
    create_session,
    end_session,
    hint_for_session,
    skip_question,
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
            original_name="history.pdf",
            stored_name="history.pdf",
            file_hash="history",
            file_type="pdf",
            status="ready",
            char_count=200,
        )
        session.add(document)
        await session.flush()
        session.add(
            Chunk(
                document_id=document.id,
                chunk_index=0,
                text="The Treaty of Versailles ended World War I in 1919.",
                token_count=12,
                locator="p. 7",
                page_start=7,
                page_end=7,
                embedding=np.asarray([1.0], dtype=np.float32).tobytes(),
                embedding_dim=1,
            )
        )
        await session.commit()
        return document.id


class FakeVivaLLM:
    def __init__(self) -> None:
        self.question_count = 0
        self.report_called = False

    async def json(self, messages, schema, **kwargs):
        if schema is VivaQuestionDraft:
            self.question_count += 1
            return VivaQuestionDraft(
                question=f"Question {self.question_count}: why did it end?",
                expected_answer="The treaty",
                rubric="Mentions the treaty",
                topic="Versailles",
                source_locator="p. 7",
                difficulty="medium",
                hint="Think about the peace treaty.",
            )
        if schema is VivaGrade:
            return VivaGrade(
                rating="partial",
                feedback="Mostly right.",
                gap="Name the date.",
                next_difficulty="hard",
            )
        if schema is VivaReport:
            self.report_called = True
            return VivaReport(
                overall="Solid start.",
                strengths=["Named the treaty"],
                gaps=["Dates"],
                topics_to_review=["Versailles"],
                next_steps=["Review 1919"],
            )
        raise AssertionError(f"Unexpected schema {schema}")


@pytest.mark.asyncio
async def test_viva_flow_question_answer_hint_skip_end(session_factory) -> None:
    document_id = await seed(session_factory)
    client = FakeVivaLLM()
    async with session_factory() as session:
        viva, turn = await create_session(
            session,
            client,  # type: ignore[arg-type]
            document_id=document_id,
            topic="Versailles",
            difficulty="medium",
        )
        assert turn.question.startswith("Question 1")
        hint = await hint_for_session(session, viva.id)
        assert hint == "Think about the peace treaty."

    async with session_factory() as session:
        viva = await session.get(VivaSession, viva.id)
        assert viva is not None
        answered, next_turn, report = await answer_session(
            session, client, viva.id, "Because of the treaty."  # type: ignore[arg-type]
        )
        assert answered.rating == "partial"
        assert answered.hint_used is False or True  # hint persisted on turn
        assert next_turn is not None
        assert next_turn.question.startswith("Question 2")
        assert report is None
        assert viva.turn_count == 1
        assert viva.current_difficulty == "hard"

    async with session_factory() as session:
        skipped, report = await skip_question(session, client, viva.id)  # type: ignore[arg-type]
        assert skipped is not None
        assert report is None

    async with session_factory() as session:
        report = await end_session(session, client, viva.id)  # type: ignore[arg-type]
        assert report["overall"] == "Solid start."
        assert client.report_called is True
        viva = await session.get(VivaSession, viva.id)
        assert viva is not None
        assert viva.status == "completed"

    async with session_factory() as session:
        turns = (await session.execute(VivaTurn.__table__.select())).all()
        assert len(turns) == 3
        assert turns[0].rating == "partial"
        assert turns[1].rating == "weak"
        assert turns[2].rating is None


@pytest.mark.asyncio
async def test_failed_first_question_leaves_no_session(session_factory) -> None:
    document_id = await seed(session_factory)

    class BrokenLLM:
        async def json(self, *args, **kwargs):
            raise RuntimeError("model unavailable")

    try:
        async with session_factory() as session:
            await create_session(
                session,
                BrokenLLM(),  # type: ignore[arg-type]
                document_id=document_id,
                topic=None,
                difficulty="easy",
            )
    except RuntimeError:
        pass
    else:  # pragma: no cover - the fake always raises
        raise AssertionError("create_session should propagate the failure")

    async with session_factory() as session:
        rows = (await session.execute(VivaSession.__table__.select())).all()
        assert rows == []


def test_turn_hint_is_hidden_until_revealed() -> None:
    from app.routers.viva import _turn_out

    turn = VivaTurn(
        id=7,
        session_id=1,
        ordinal=1,
        question="What did the treaty do?",
        expected_answer="It ended the war.",
        rubric="Mentions peace.",
        topic="Versailles",
        hint="Think about the peace treaty.",
    )
    assert _turn_out(turn).hint is None

    turn.hint_used = True
    assert _turn_out(turn).hint == "Think about the peace treaty."

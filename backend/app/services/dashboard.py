"""Dashboard aggregates computed from real database rows."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import (
    Conversation,
    Document,
    LLMCall,
    Message,
    Quiz,
    QuizAnswer,
    QuizQuestion,
    VivaSession,
    VivaTurn,
)
from app.schemas.dashboard import (
    DashboardResponse,
    DashboardStats,
    LLMUsage,
    ModelUsage,
    RecentActivity,
    ScorePoint,
    TopicMastery,
)


async def build_dashboard(session: AsyncSession) -> DashboardResponse:
    documents_total = await _count(session, Document)
    documents_ready = await _count(session, Document, Document.status == "ready")
    documents_failed = await _count(session, Document, Document.status == "failed")
    documents_indexing = documents_total - documents_ready - documents_failed
    quizzes_total = await _count(session, Quiz)
    quizzes_submitted = await _count(session, Quiz, Quiz.status == "submitted")
    average_score = (
        await session.execute(
            select(func.avg(Quiz.score)).where(Quiz.status == "submitted")
        )
    ).scalar_one_or_none()
    viva_sessions = await _count(session, VivaSession)
    viva_completed = await _count(session, VivaSession, VivaSession.status == "completed")
    conversations = await _count(session, Conversation)

    score_rows = (
        await session.execute(
            select(Quiz.id, Quiz.submitted_at, Quiz.score)
            .where(Quiz.status == "submitted", Quiz.score.is_not(None))
            .order_by(Quiz.submitted_at.desc())
            .limit(20)
        )
    ).all()
    score_trend = [
        ScorePoint(date=submitted_at, score=float(score), quiz_id=quiz_id)
        for quiz_id, submitted_at, score in reversed(score_rows)
        if submitted_at is not None
    ]

    mastery_rows = (
        await session.execute(
            select(
                QuizQuestion.topic,
                func.count(QuizAnswer.id),
                func.sum(case((QuizAnswer.is_correct.is_(True), 1), else_=0)),
            )
            .join(QuizAnswer, QuizAnswer.question_id == QuizQuestion.id)
            .join(Quiz, Quiz.id == QuizQuestion.quiz_id)
            .where(Quiz.status == "submitted")
            .group_by(QuizQuestion.topic)
        )
    ).all()
    mastery = []
    for topic, attempts, correct in mastery_rows:
        attempts = int(attempts or 0)
        correct = int(correct or 0)
        mastery.append(
            TopicMastery(
                topic=topic or "General",
                attempts=attempts,
                correct=correct,
                mastery=round((correct / attempts) * 100, 1) if attempts else 0.0,
            )
        )
    mastery.sort(key=lambda item: (-item.mastery, item.topic))
    weakest = sorted(mastery, key=lambda item: (item.mastery, -item.attempts))[:5]

    recent = await _recent_activity(session)
    streak = await _streak(session)
    usage = await _llm_usage(session)

    return DashboardResponse(
        stats=DashboardStats(
            documents_total=documents_total,
            documents_ready=documents_ready,
            documents_indexing=max(documents_indexing, 0),
            documents_failed=documents_failed,
            quizzes_total=quizzes_total,
            quizzes_submitted=quizzes_submitted,
            average_score=round(float(average_score), 1)
            if average_score is not None
            else None,
            viva_sessions=viva_sessions,
            viva_completed=viva_completed,
            conversations=conversations,
            streak_days=streak,
        ),
        score_trend=score_trend,
        mastery=mastery,
        weakest_topics=weakest,
        recent_activity=recent,
        llm_usage=usage,
    )


async def _count(session: AsyncSession, model, *conditions) -> int:  # type: ignore[no-untyped-def]
    statement = select(func.count()).select_from(model)
    for condition in conditions:
        statement = statement.where(condition)
    return int((await session.execute(statement)).scalar_one())


async def _recent_activity(session: AsyncSession) -> list[RecentActivity]:
    items: list[RecentActivity] = []
    documents = (
        await session.execute(select(Document).order_by(Document.created_at.desc()).limit(5))
    ).scalars()
    for document in documents:
        items.append(
            RecentActivity(
                kind="document",
                title=document.original_name,
                detail=f"Document {document.status}",
                timestamp=document.created_at,
            )
        )
    quizzes = (
        await session.execute(
            select(Quiz).where(Quiz.status == "submitted").order_by(Quiz.submitted_at.desc()).limit(5)
        )
    ).scalars()
    for quiz in quizzes:
        items.append(
            RecentActivity(
                kind="quiz",
                title=quiz.topic or "Quiz",
                detail=f"Scored {quiz.score:.0f}%"
                if quiz.score is not None
                else "Submitted",
                timestamp=quiz.submitted_at or quiz.created_at,
            )
        )
    vivas = (
        await session.execute(
            select(VivaSession).order_by(VivaSession.started_at.desc()).limit(5)
        )
    ).scalars()
    for viva in vivas:
        items.append(
            RecentActivity(
                kind="viva",
                title=viva.topic or "Viva session",
                detail=f"{viva.turn_count} question(s) answered",
                timestamp=viva.ended_at or viva.started_at,
            )
        )
    chats = (
        await session.execute(
            select(Conversation).order_by(Conversation.updated_at.desc()).limit(5)
        )
    ).scalars()
    for conversation in chats:
        items.append(
            RecentActivity(
                kind="chat",
                title=conversation.title,
                detail="Document chat",
                timestamp=conversation.updated_at,
            )
        )
    items.sort(key=lambda item: item.timestamp, reverse=True)
    return items[:10]


async def _streak(session: AsyncSession) -> int:
    timestamps: list[datetime] = []
    timestamps += list(
        (await session.execute(select(Quiz.submitted_at).where(Quiz.submitted_at.is_not(None))))
        .scalars()
        .all()
    )
    timestamps += list(
        (await session.execute(select(VivaTurn.answered_at).where(VivaTurn.answered_at.is_not(None))))
        .scalars()
        .all()
    )
    timestamps += list(
        (await session.execute(select(Message.created_at).where(Message.role == "user")))
        .scalars()
        .all()
    )
    timestamps += list((await session.execute(select(Document.created_at))).scalars().all())
    days = {item.date() for item in timestamps if item}
    if not days:
        return 0
    today = date.today()
    cursor = today if today in days else today - timedelta(days=1)
    if cursor not in days:
        return 0
    streak = 0
    while cursor in days:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


async def _llm_usage(session: AsyncSession) -> LLMUsage:
    rows = (
        await session.execute(
            select(
                LLMCall.model,
                func.count(LLMCall.id),
                func.sum(case((LLMCall.status != "success", 1), else_=0)),
                func.coalesce(func.sum(LLMCall.prompt_tokens), 0),
                func.coalesce(func.sum(LLMCall.completion_tokens), 0),
                func.coalesce(func.avg(LLMCall.latency_ms), 0.0),
            ).group_by(LLMCall.model)
        )
    ).all()
    by_model = [
        ModelUsage(
            model=model,
            calls=int(calls),
            failures=int(failures or 0),
            prompt_tokens=int(prompt_tokens or 0),
            completion_tokens=int(completion_tokens or 0),
            average_latency_ms=round(float(latency or 0), 0),
        )
        for model, calls, failures, prompt_tokens, completion_tokens, latency in rows
    ]
    by_model.sort(key=lambda item: item.calls, reverse=True)
    totals = (
        await session.execute(
            select(
                func.count(LLMCall.id),
                func.sum(case((LLMCall.status != "success", 1), else_=0)),
                func.coalesce(func.sum(LLMCall.prompt_tokens), 0),
                func.coalesce(func.sum(LLMCall.completion_tokens), 0),
                func.coalesce(func.avg(LLMCall.latency_ms), 0.0),
            )
        )
    ).one()
    return LLMUsage(
        calls=int(totals[0] or 0),
        failures=int(totals[1] or 0),
        prompt_tokens=int(totals[2] or 0),
        completion_tokens=int(totals[3] or 0),
        average_latency_ms=round(float(totals[4] or 0), 0),
        by_model=by_model,
    )

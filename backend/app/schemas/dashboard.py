from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class DashboardStats(BaseModel):
    documents_total: int
    documents_ready: int
    documents_indexing: int
    documents_failed: int
    quizzes_total: int
    quizzes_submitted: int
    average_score: float | None
    viva_sessions: int
    viva_completed: int
    conversations: int
    streak_days: int


class ScorePoint(BaseModel):
    date: datetime
    score: float
    quiz_id: int


class TopicMastery(BaseModel):
    topic: str
    attempts: int
    correct: int
    mastery: float


class RecentActivity(BaseModel):
    kind: str
    title: str
    detail: str | None
    timestamp: datetime


class ModelUsage(BaseModel):
    model: str
    calls: int
    failures: int
    prompt_tokens: int
    completion_tokens: int
    average_latency_ms: float


class LLMUsage(BaseModel):
    calls: int
    failures: int
    prompt_tokens: int
    completion_tokens: int
    average_latency_ms: float
    by_model: list[ModelUsage]


class DashboardResponse(BaseModel):
    stats: DashboardStats
    score_trend: list[ScorePoint]
    mastery: list[TopicMastery]
    weakest_topics: list[TopicMastery]
    recent_activity: list[RecentActivity]
    llm_usage: LLMUsage

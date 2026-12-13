from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

QuestionType = Literal["mcq", "true_false", "short_answer"]
Difficulty = Literal["easy", "medium", "hard"]


class QuizCreate(BaseModel):
    document_id: int | None = None
    topic: str | None = Field(default=None, max_length=200)
    difficulty: Difficulty = "medium"
    question_count: int = Field(default=10, ge=5, le=20)
    types: list[QuestionType] = Field(
        default_factory=lambda: ["mcq", "true_false", "short_answer"]
    )

    @model_validator(mode="after")
    def require_type(self) -> QuizCreate:
        if not self.types:
            raise ValueError("Choose at least one question type.")
        return self


class QuizDraftQuestion(BaseModel):
    question_type: QuestionType
    prompt: str = Field(min_length=3)
    options: list[str] = Field(default_factory=list)
    correct_answer: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    rubric: str | None = None
    topic: str = "General"
    source_locator: str | None = None
    difficulty: Difficulty = "medium"

    @model_validator(mode="after")
    def check_shape(self) -> QuizDraftQuestion:
        if self.question_type == "mcq":
            if len(self.options) != 4:
                raise ValueError("MCQ questions need exactly four options.")
            if self.correct_answer not in self.options:
                raise ValueError("The correct answer must match an option.")
        elif self.question_type == "true_false":
            self.options = ["True", "False"]
            if self.correct_answer not in self.options:
                raise ValueError("True/false answers must be True or False.")
        else:
            self.options = []
            if not self.rubric:
                raise ValueError("Short-answer questions need a rubric.")
        return self


class QuizDraftPayload(BaseModel):
    questions: list[QuizDraftQuestion] = Field(min_length=1, max_length=20)


class PublicQuestion(BaseModel):
    id: int
    ordinal: int
    question_type: QuestionType
    prompt: str
    options: list[str]
    topic: str
    difficulty: Difficulty
    points: float
    source_locator: str | None = None


class QuizSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int | None
    source_document_name: str | None
    topic: str | None
    difficulty: str
    question_count: int
    types: list[str]
    status: str
    error_message: str | None = None
    parent_quiz_id: int | None = None
    score: float | None = None
    submitted_at: datetime | None = None
    created_at: datetime


class QuizOut(QuizSummary):
    questions: list[PublicQuestion] = []


class QuizListResponse(BaseModel):
    quizzes: list[QuizSummary]


class AnswerSubmission(BaseModel):
    question_id: int
    answer: str = Field(default="", max_length=4000)


class QuizSubmitRequest(BaseModel):
    answers: list[AnswerSubmission] = Field(default_factory=list)


class GradedQuestion(PublicQuestion):
    user_answer: str
    is_correct: bool
    awarded_points: float
    max_points: float
    feedback: str | None = None
    correct_answer: str
    explanation: str
    rubric: str | None = None
    graded_by: str


class QuizResult(QuizSummary):
    questions: list[GradedQuestion] = []
    correct_count: int = 0
    total_points: float = 0.0
    awarded_points: float = 0.0


class RetryRequest(BaseModel):
    question_count: int | None = Field(default=None, ge=5, le=20)

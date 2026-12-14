import { useState } from 'react'
import { ApiError } from '../api/client'
import { DocumentSelect } from '../components/DocumentSelect'
import { ErrorNotice, Spinner } from '../components/Feedback'
import { Icon } from '../components/Icon'
import { PageHeading } from '../components/PageHeading'
import { StatusBadge } from '../components/StatusBadge'
import { useDocuments } from '../hooks/useDocuments'
import {
  useCreateQuiz,
  useDeleteQuiz,
  useQuiz,
  useQuizResult,
  useQuizzes,
  useRetryQuiz,
  useSubmitQuiz,
} from '../hooks/useQuizzes'
import { formatDate, scoreTone } from '../lib/format'
import type {
  Difficulty,
  GradedQuestion,
  PublicQuestion,
  QuestionType,
  QuizOut,
} from '../types/api'

const typeOptions: Array<{ value: QuestionType; label: string }> = [
  { value: 'mcq', label: 'Multiple choice' },
  { value: 'true_false', label: 'True / false' },
  { value: 'short_answer', label: 'Short answer' },
]

export function QuizPage() {
  const documents = useDocuments()
  const quizzes = useQuizzes()
  const createQuiz = useCreateQuiz()
  const [activeId, setActiveId] = useState<number | null>(null)

  const [documentId, setDocumentId] = useState<number | null>(null)
  const [topic, setTopic] = useState('')
  const [difficulty, setDifficulty] = useState<Difficulty>('medium')
  const [count, setCount] = useState(10)
  const [types, setTypes] = useState<QuestionType[]>([
    'mcq',
    'true_false',
    'short_answer',
  ])
  const [createError, setCreateError] = useState<string | null>(null)

  async function generate() {
    setCreateError(null)
    if (!types.length) {
      setCreateError('Choose at least one question type.')
      return
    }
    try {
      const quiz = await createQuiz.mutateAsync({
        document_id: documentId,
        topic: topic.trim() || null,
        difficulty,
        question_count: count,
        types,
      })
      setActiveId(quiz.id)
    } catch (error) {
      setCreateError(
        error instanceof ApiError
          ? error.message
          : 'Could not generate the quiz. Try again.',
      )
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="Practice"
        title="Quiz"
        description="Generate exam-style questions from your documents, then see exactly what you missed."
        actions={
          activeId !== null ? (
            <button
              type="button"
              className="secondary-button"
              onClick={() => setActiveId(null)}
            >
              New quiz
            </button>
          ) : null
        }
      />

      {activeId !== null ? (
        <QuizWorkspace
          quizId={activeId}
          onRetry={(quiz) => setActiveId(quiz.id)}
          onClose={() => setActiveId(null)}
        />
      ) : (
        <>
          <section className="panel">
            <div className="section-heading">
              <div>
                <h2 className="section-title">Create a quiz</h2>
                <p className="section-description">
                  Correct answers and explanations stay on the server until you submit.
                </p>
              </div>
            </div>

            <div className="form-grid">
              <DocumentSelect
                documents={documents.data?.documents ?? []}
                value={documentId}
                onChange={setDocumentId}
                id="quiz-document"
              />
              <div className="field">
                <label className="field-label" htmlFor="quiz-topic">
                  Topic <span className="field-optional">optional</span>
                </label>
                <input
                  id="quiz-topic"
                  className="text-input"
                  value={topic}
                  onChange={(event) => setTopic(event.target.value)}
                  placeholder="e.g. cell division"
                  maxLength={200}
                />
              </div>
              <div className="field">
                <span className="field-label">Difficulty</span>
                <div className="segmented">
                  {(['easy', 'medium', 'hard'] as Difficulty[]).map((value) => (
                    <button
                      key={value}
                      type="button"
                      className={`segmented-button${difficulty === value ? ' is-active' : ''}`}
                      onClick={() => setDifficulty(value)}
                    >
                      {value}
                    </button>
                  ))}
                </div>
              </div>
              <div className="field">
                <label className="field-label" htmlFor="quiz-count">
                  Questions: {count}
                </label>
                <input
                  id="quiz-count"
                  type="range"
                  min={5}
                  max={20}
                  step={1}
                  value={count}
                  onChange={(event) => setCount(Number(event.target.value))}
                  className="range-input"
                />
              </div>
              <fieldset className="field field-span-2">
                <legend className="field-label">Question types</legend>
                <div className="check-row">
                  {typeOptions.map((option) => (
                    <label key={option.value} className="check-pill">
                      <input
                        type="checkbox"
                        checked={types.includes(option.value)}
                        onChange={(event) =>
                          setTypes((current) =>
                            event.target.checked
                              ? [...current, option.value]
                              : current.filter((item) => item !== option.value),
                          )
                        }
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
              </fieldset>
            </div>

            {createError ? <ErrorNotice message={createError} /> : null}

            <div className="form-footer">
              <button
                type="button"
                className="primary-button"
                onClick={() => void generate()}
                disabled={createQuiz.isPending}
              >
                {createQuiz.isPending ? (
                  <>
                    <Spinner /> Writing questions…
                  </>
                ) : (
                  <>
                    <Icon name="spark" className="h-4 w-4" />
                    Generate quiz
                  </>
                )}
              </button>
            </div>
          </section>

          <section className="panel">
            <div className="section-heading">
              <div>
                <h2 className="section-title">Quiz history</h2>
                <p className="section-description">Open a past quiz or retry its misses.</p>
              </div>
            </div>
            {quizzes.isLoading ? <div className="skeleton-line w-1/2" /> : null}
            {quizzes.isError ? (
              <ErrorNotice
                message="Could not load quiz history."
                onRetry={() => void quizzes.refetch()}
              />
            ) : null}
            {quizzes.data && quizzes.data.quizzes.length === 0 ? (
              <p className="panel-empty">No quizzes yet. Generate your first one above.</p>
            ) : null}
            <ul className="history-list">
              {(quizzes.data?.quizzes ?? []).map((quiz) => (
                <li key={quiz.id} className="history-row">
                  <button
                    type="button"
                    className="history-main"
                    onClick={() => setActiveId(quiz.id)}
                  >
                    <span className="history-title">
                      {quiz.topic || quiz.source_document_name || 'Mixed quiz'}
                    </span>
                    <span className="history-meta">
                      {formatDate(quiz.created_at)} · {quiz.question_count} questions ·{' '}
                      {quiz.difficulty}
                    </span>
                  </button>
                  <div className="history-actions">
                    {quiz.status === 'submitted' ? (
                      <span className={`score-pill ${scoreTone(quiz.score)}`}>
                        {quiz.score !== null ? `${quiz.score.toFixed(0)}%` : '—'}
                      </span>
                    ) : (
                      <StatusBadge status={quiz.status} />
                    )}
                    <button
                      type="button"
                      className="text-link"
                      onClick={() => setActiveId(quiz.id)}
                    >
                      Open
                    </button>
                    <DeleteQuizButton id={quiz.id} />
                  </div>
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
    </>
  )
}

function DeleteQuizButton({ id }: { id: number }) {
  const remove = useDeleteQuiz()
  return (
    <button
      type="button"
      className="text-link is-danger"
      onClick={() => {
        if (window.confirm('Delete this quiz and its answers?')) remove.mutate(id)
      }}
      disabled={remove.isPending}
    >
      Delete
    </button>
  )
}

function QuizWorkspace({
  quizId,
  onRetry,
  onClose,
}: {
  quizId: number
  onRetry: (quiz: QuizOut) => void
  onClose: () => void
}) {
  const quiz = useQuiz(quizId)
  const result = useQuizResult(quiz?.data?.status === 'submitted' ? quizId : null)
  const retry = useRetryQuiz()

  if (quiz.isLoading) return <div className="panel"><Spinner /> Loading quiz…</div>
  if (quiz.isError || !quiz.data) {
    return (
      <ErrorNotice
        message={
          quiz.error instanceof ApiError ? quiz.error.message : 'Could not load quiz.'
        }
        onRetry={() => void quiz.refetch()}
      />
    )
  }

  if (quiz.data.status === 'submitted') {
    if (result.isLoading) return <div className="panel"><Spinner /> Loading results…</div>
    if (result.isError || !result.data) {
      return <ErrorNotice message="Could not load quiz results." />
    }
    return (
      <QuizResults
        result={result.data}
        retrying={retry.isPending}
        onRetry={() => {
          if (window.confirm('Generate a fresh quiz from the questions you missed?')) {
            retry.mutate(
              { id: quizId },
              {
                onSuccess: (next) => onRetry(next),
                onError: (error) =>
                  window.alert(
                    error instanceof ApiError ? error.message : 'Retry failed.',
                  ),
              },
            )
          }
        }}
        onClose={onClose}
      />
    )
  }

  return <QuizRunner quiz={quiz.data} onClose={onClose} />
}

function QuizRunner({ quiz, onClose }: { quiz: QuizOut; onClose: () => void }) {
  const submit = useSubmitQuiz()
  const [answers, setAnswers] = useState<Record<number, string>>({})
  const answered = Object.values(answers).filter((value) => value.trim()).length

  function setAnswer(questionId: number, value: string) {
    setAnswers((current) => ({ ...current, [questionId]: value }))
  }

  return (
    <section className="panel">
      <div className="section-heading">
        <div>
          <h2 className="section-title">{quiz.topic || 'Practice quiz'}</h2>
          <p className="section-description">
            {quiz.question_count} questions · {quiz.difficulty} ·{' '}
            {quiz.source_document_name ?? 'mixed documents'}
          </p>
        </div>
        <span className="progress-pill">
          {answered} / {quiz.question_count} answered
        </span>
      </div>

      <ol className="question-list">
        {quiz.questions.map((question) => (
          <li key={question.id} className="question-card">
            <div className="question-head">
              <span className="question-number">Q{question.ordinal}</span>
              <StatusBadge status={question.question_type} />
              <span className="question-locator">{question.source_locator}</span>
            </div>
            <p className="question-prompt">{question.prompt}</p>
            <QuestionInput
              question={question}
              value={answers[question.id] ?? ''}
              onChange={(value) => setAnswer(question.id, value)}
            />
          </li>
        ))}
      </ol>

      {submit.isError ? (
        <ErrorNotice
          message={
            submit.error instanceof ApiError
              ? submit.error.message
              : 'Could not submit the quiz.'
          }
        />
      ) : null}

      <div className="form-footer">
        <button type="button" className="secondary-button" onClick={onClose}>
          Back to quizzes
        </button>
        <button
          type="button"
          className="primary-button"
          disabled={submit.isPending}
          onClick={() => {
            if (
              answered < quiz.question_count &&
              !window.confirm(
                `${quiz.question_count - answered} question(s) are unanswered. Submit anyway?`,
              )
            ) {
              return
            }
            submit.mutate({
              id: quiz.id,
              answers: quiz.questions.map((question) => ({
                question_id: question.id,
                answer: answers[question.id] ?? '',
              })),
            })
          }}
        >
          {submit.isPending ? <Spinner /> : <Icon name="quiz" className="h-4 w-4" />}
          Submit for grading
        </button>
      </div>
    </section>
  )
}

function QuestionInput({
  question,
  value,
  onChange,
}: {
  question: PublicQuestion
  value: string
  onChange: (value: string) => void
}) {
  if (question.question_type === 'short_answer') {
    return (
      <textarea
        className="text-input"
        rows={3}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder="Write a short answer…"
      />
    )
  }
  return (
    <div className="option-list">
      {question.options.map((option) => (
        <label
          key={option}
          className={`option-row${value === option ? ' is-selected' : ''}`}
        >
          <input
            type="radio"
            name={`question-${question.id}`}
            checked={value === option}
            onChange={() => onChange(option)}
          />
          <span>{option}</span>
        </label>
      ))}
    </div>
  )
}

function QuizResults({
  result,
  retrying,
  onRetry,
  onClose,
}: {
  result: import('../types/api').QuizResult
  retrying: boolean
  onRetry: () => void
  onClose: () => void
}) {
  return (
    <section className="panel">
      <div className="result-hero">
        <div className={`score-ring ${scoreTone(result.score)}`}>
          <span className="score-number">
            {result.score !== null ? result.score.toFixed(0) : '—'}
          </span>
          <span className="score-suffix">%</span>
        </div>
        <div>
          <h2 className="section-title">Quiz results</h2>
          <p className="section-description">
            {result.correct_count} of {result.questions.length} correct ·{' '}
            {result.awarded_points.toFixed(1)} / {result.total_points.toFixed(1)} points
          </p>
          <div className="action-row mt-3">
            <button type="button" className="secondary-button" onClick={onClose}>
              Back to quizzes
            </button>
            {result.correct_count < result.questions.length ? (
              <button
                type="button"
                className="primary-button"
                onClick={onRetry}
                disabled={retrying}
              >
                {retrying ? <Spinner /> : <Icon name="spark" className="h-4 w-4" />}
                Retry missed questions
              </button>
            ) : (
              <span className="perfect-note">Perfect score — nothing to retry.</span>
            )}
          </div>
        </div>
      </div>

      <ol className="question-list">
        {result.questions.map((question) => (
          <GradedQuestionCard key={question.id} question={question} />
        ))}
      </ol>
    </section>
  )
}

function GradedQuestionCard({ question }: { question: GradedQuestion }) {
  return (
    <li
      className={`question-card is-graded ${question.is_correct ? 'is-correct' : 'is-wrong'}`}
    >
      <div className="question-head">
        <span className="question-number">Q{question.ordinal}</span>
        <StatusBadge status={question.question_type} />
        <span
          className={`verdict ${question.is_correct ? 'is-correct' : 'is-wrong'}`}
        >
          {question.is_correct ? 'Correct' : 'Review'}
        </span>
        <span className="question-locator">
          {question.awarded_points.toFixed(1)} / {question.max_points.toFixed(1)} pts
        </span>
      </div>
      <p className="question-prompt">{question.prompt}</p>
      <div className="answer-grid">
        <div>
          <span className="answer-label">Your answer</span>
          <p className="answer-text">
            {question.user_answer.trim() || <em>No answer</em>}
          </p>
        </div>
        <div>
          <span className="answer-label">Model answer</span>
          <p className="answer-text">{question.correct_answer}</p>
        </div>
      </div>
      {question.feedback ? (
        <p className="answer-feedback">{question.feedback}</p>
      ) : null}
      <p className="answer-explanation">
        <strong>Why:</strong> {question.explanation}
      </p>
    </li>
  )
}

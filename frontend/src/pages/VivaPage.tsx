import { useState } from 'react'
import { ApiError } from '../api/client'
import { DocumentSelect } from '../components/DocumentSelect'
import { EmptyState } from '../components/EmptyState'
import { ErrorNotice, Spinner } from '../components/Feedback'
import { Icon } from '../components/Icon'
import { PageHeading } from '../components/PageHeading'
import { StatusBadge } from '../components/StatusBadge'
import { useDocuments } from '../hooks/useDocuments'
import {
  useAnswerViva,
  useDeleteViva,
  useEndViva,
  useHintViva,
  useSkipViva,
  useStartViva,
  useVivaSession,
  useVivaSessions,
} from '../hooks/useViva'
import { formatDate } from '../lib/format'
import type { Difficulty, VivaReport, VivaTurnOut } from '../types/api'

export function VivaPage() {
  const documents = useDocuments()
  const sessions = useVivaSessions()
  const start = useStartViva()
  const [activeId, setActiveId] = useState<number | null>(null)
  const [documentId, setDocumentId] = useState<number | null>(null)
  const [topic, setTopic] = useState('')
  const [difficulty, setDifficulty] = useState<Difficulty>('medium')
  const [error, setError] = useState<string | null>(null)

  async function begin() {
    setError(null)
    try {
      const session = await start.mutateAsync({
        document_id: documentId,
        topic: topic.trim() || null,
        difficulty,
      })
      setActiveId(session.id)
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : 'Could not start the viva.',
      )
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="Oral exam"
        title="Viva"
        description="One question at a time, with adaptive difficulty, hints, and a final report."
        actions={
          activeId !== null ? (
            <button
              type="button"
              className="secondary-button"
              onClick={() => setActiveId(null)}
            >
              Back to viva home
            </button>
          ) : null
        }
      />

      {activeId !== null ? (
        <VivaWorkspace
          sessionId={activeId}
          onClose={() => setActiveId(null)}
          onRestart={() => setActiveId(null)}
        />
      ) : (
        <>
          <section className="panel">
            <div className="section-heading">
              <div>
                <h2 className="section-title">Start a viva</h2>
                <p className="section-description">
                  The examiner asks one question at a time and adjusts difficulty to
                  your answers.
                </p>
              </div>
            </div>
            <div className="form-grid">
              <DocumentSelect
                documents={documents.data?.documents ?? []}
                value={documentId}
                onChange={setDocumentId}
                id="viva-document"
              />
              <div className="field">
                <label className="field-label" htmlFor="viva-topic">
                  Topic <span className="field-optional">optional</span>
                </label>
                <input
                  id="viva-topic"
                  className="text-input"
                  value={topic}
                  onChange={(event) => setTopic(event.target.value)}
                  placeholder="e.g. the French Revolution"
                  maxLength={200}
                />
              </div>
              <div className="field">
                <span className="field-label">Starting difficulty</span>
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
            </div>
            {error ? <ErrorNotice message={error} /> : null}
            <div className="form-footer">
              <button
                type="button"
                className="primary-button"
                onClick={() => void begin()}
                disabled={start.isPending}
              >
                {start.isPending ? <Spinner /> : <Icon name="viva" className="h-4 w-4" />}
                Start viva
              </button>
            </div>
          </section>

          <section className="panel">
            <div className="section-heading">
              <div>
                <h2 className="section-title">Past sessions</h2>
                <p className="section-description">Open a report or review the transcript.</p>
              </div>
            </div>
            {sessions.isLoading ? <div className="skeleton-line w-1/2" /> : null}
            {sessions.data && sessions.data.sessions.length === 0 ? (
              <p className="panel-empty">No viva sessions yet.</p>
            ) : null}
            <ul className="history-list">
              {(sessions.data?.sessions ?? []).map((session) => (
                <li key={session.id} className="history-row">
                  <button
                    type="button"
                    className="history-main"
                    onClick={() => setActiveId(session.id)}
                  >
                    <span className="history-title">
                      {session.topic || session.source_document_name || 'Viva session'}
                    </span>
                    <span className="history-meta">
                      {formatDate(session.started_at)} · {session.turn_count} answered ·{' '}
                      {session.current_difficulty}
                    </span>
                  </button>
                  <div className="history-actions">
                    <StatusBadge status={session.status} />
                    <button
                      type="button"
                      className="text-link"
                      onClick={() => setActiveId(session.id)}
                    >
                      Open
                    </button>
                    <DeleteVivaButton id={session.id} />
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

function DeleteVivaButton({ id }: { id: number }) {
  const remove = useDeleteViva()
  return (
    <button
      type="button"
      className="text-link is-danger"
      disabled={remove.isPending}
      onClick={() => {
        if (window.confirm('Delete this viva session and its transcript?')) {
          remove.mutate(id)
        }
      }}
    >
      Delete
    </button>
  )
}

function VivaWorkspace({
  sessionId,
  onClose,
  onRestart,
}: {
  sessionId: number
  onClose: () => void
  onRestart: () => void
}) {
  const detail = useVivaSession(sessionId)
  const answer = useAnswerViva()
  const hint = useHintViva()
  const skip = useSkipViva()
  const end = useEndViva()
  const [draft, setDraft] = useState('')
  const [feedback, setFeedback] = useState<{
    rating: string
    feedback: string
    gap: string
  } | null>(null)
  const [hintText, setHintText] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  if (detail.isLoading) {
    return (
      <div className="panel">
        <Spinner /> Loading session…
      </div>
    )
  }
  if (detail.isError || !detail.data) {
    return (
      <ErrorNotice
        message={
          detail.error instanceof ApiError
            ? detail.error.message
            : 'Could not load the viva session.'
        }
        onRetry={() => void detail.refetch()}
      />
    )
  }

  const session = detail.data
  const current = [...session.turns]
    .reverse()
    .find((turn) => turn.rating === null)
  const answered = session.turns.filter((turn) => turn.rating !== null)
  const report = session.report

  if (session.status === 'completed' || (!current && report)) {
    return (
      <section className="panel">
        <ReportView report={report} turns={answered} onRestart={onRestart} onClose={onClose} />
      </section>
    )
  }

  return (
    <div className="viva-layout">
      <section className="panel viva-main">
        <div className="section-heading">
          <div>
            <h2 className="section-title">
              {session.topic || session.source_document_name || 'Viva'}
            </h2>
            <p className="section-description">
              Question {Math.min(session.turn_count + 1, 20)} · adaptive difficulty
            </p>
          </div>
          <div className="action-row">
            <span className="difficulty-pill">{session.current_difficulty}</span>
            <span className="progress-pill">
              {session.turn_count} answered
            </span>
          </div>
        </div>

        {current ? (
          <div className="viva-question">
            <div className="question-head">
              <span className="question-number">Q{current.ordinal}</span>
              <StatusBadge status={current.difficulty} />
              <span className="question-locator">{current.source_locator}</span>
            </div>
            <p className="viva-prompt">{current.question}</p>
            {current.hint_used ? (
              <p className="viva-hint">
                <strong>Hint used:</strong>{' '}
                {hintText ?? current.hint ?? 'Hint already revealed.'}
              </p>
            ) : hintText ? (
              <p className="viva-hint">
                <strong>Hint:</strong> {hintText}
              </p>
            ) : null}
          </div>
        ) : (
          <p className="panel-empty">No active question. End the session for a report.</p>
        )}

        {feedback ? (
          <div className={`viva-feedback is-${feedback.rating}`}>
            <div className="feedback-head">
              <span className={`rating-badge is-${feedback.rating}`}>
                {feedback.rating}
              </span>
              <span className="feedback-label">Examiner feedback</span>
            </div>
            <p>{feedback.feedback}</p>
            {feedback.gap ? (
              <p className="feedback-gap">
                <strong>Review:</strong> {feedback.gap}
              </p>
            ) : null}
          </div>
        ) : null}

        {error ? <ErrorNotice message={error} /> : null}

        <form
          className="viva-answer"
          onSubmit={(event) => {
            event.preventDefault()
            if (!draft.trim() || !current) return
            setError(null)
            setFeedback(null)
            setHintText(null)
            answer.mutate(
              { id: sessionId, answer: draft.trim() },
              {
                onSuccess: (response) => {
                  setFeedback(response.feedback)
                  setDraft('')
                  void detail.refetch()
                },
                onError: (caught) =>
                  setError(
                    caught instanceof ApiError
                      ? caught.message
                      : 'Could not submit the answer.',
                  ),
              },
            )
          }}
        >
          <label className="field-label" htmlFor="viva-answer">
            Your answer
          </label>
          <textarea
            id="viva-answer"
            className="text-input"
            rows={4}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Answer aloud in your head, then type the key points here…"
            disabled={!current || answer.isPending}
          />
          <div className="form-footer">
            <button
              type="button"
              className="secondary-button"
              disabled={!current || hint.isPending}
              onClick={() => {
                setError(null)
                hint.mutate(sessionId, {
                  onSuccess: (response) => {
                    setHintText(response.hint)
                    void detail.refetch()
                  },
                  onError: (caught) =>
                    setError(
                      caught instanceof ApiError
                        ? caught.message
                        : 'Could not fetch a hint.',
                    ),
                })
              }}
            >
              Give me a hint
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={!current || skip.isPending}
              onClick={() => {
                setError(null)
                setFeedback(null)
                setHintText(null)
                skip.mutate(sessionId, {
                  onSuccess: () => {
                    setDraft('')
                    void detail.refetch()
                  },
                  onError: (caught) =>
                    setError(
                      caught instanceof ApiError
                        ? caught.message
                        : 'Could not skip the question.',
                    ),
                })
              }}
            >
              Skip question
            </button>
            <button
              type="button"
              className="secondary-button is-danger"
              disabled={end.isPending}
              onClick={() => {
                if (!window.confirm('End the viva and generate the report?')) return
                setError(null)
                end.mutate(sessionId, {
                  onSuccess: () => void detail.refetch(),
                  onError: (caught) =>
                    setError(
                      caught instanceof ApiError
                        ? caught.message
                        : 'Could not end the session.',
                    ),
                })
              }}
            >
              End &amp; get report
            </button>
            <button
              type="submit"
              className="primary-button"
              disabled={!current || answer.isPending || !draft.trim()}
            >
              {answer.isPending ? <Spinner /> : <Icon name="arrow" className="h-4 w-4" />}
              Submit answer
            </button>
          </div>
        </form>
      </section>

      <aside className="panel viva-side">
        <div className="section-heading">
          <div>
            <h2 className="section-title">Transcript</h2>
            <p className="section-description">Answered questions in order.</p>
          </div>
        </div>
        {answered.length === 0 ? (
          <p className="panel-empty">Your answers will appear here.</p>
        ) : (
          <ol className="viva-transcript">
            {answered.map((turn) => (
              <TranscriptItem key={turn.id} turn={turn} />
            ))}
          </ol>
        )}
      </aside>
    </div>
  )
}

function TranscriptItem({ turn }: { turn: VivaTurnOut }) {
  return (
    <li className="transcript-item">
      <div className="transcript-head">
        <span className="question-number">Q{turn.ordinal}</span>
        {turn.rating ? (
          <span className={`rating-badge is-${turn.rating}`}>{turn.rating}</span>
        ) : null}
      </div>
      <p className="transcript-question">{turn.question}</p>
      {turn.answer_text ? (
        <p className="transcript-answer">{turn.answer_text}</p>
      ) : (
        <p className="transcript-answer is-muted">Skipped</p>
      )}
    </li>
  )
}

function ReportView({
  report,
  turns,
  onRestart,
  onClose,
}: {
  report: VivaReport | null
  turns: VivaTurnOut[]
  onRestart: () => void
  onClose: () => void
}) {
  const strong = turns.filter((turn) => turn.rating === 'strong').length
  const partial = turns.filter((turn) => turn.rating === 'partial').length
  const weak = turns.filter((turn) => turn.rating === 'weak').length
  return (
    <>
      <div className="section-heading">
        <div>
          <h2 className="section-title">Viva report</h2>
          <p className="section-description">
            {turns.length} questions answered · {strong} strong · {partial} partial ·{' '}
            {weak} weak
          </p>
        </div>
        <div className="action-row">
          <button type="button" className="secondary-button" onClick={onClose}>
            All sessions
          </button>
          <button type="button" className="primary-button" onClick={onRestart}>
            <Icon name="viva" className="h-4 w-4" />
            Start another
          </button>
        </div>
      </div>

      {report ? (
        <div className="report">
          <p className="report-overall">{report.overall}</p>
          <div className="report-grid">
            <ReportList title="Strengths" items={report.strengths} tone="good" />
            <ReportList title="Gaps" items={report.gaps} tone="low" />
            <ReportList
              title="Topics to review"
              items={report.topics_to_review}
              tone="mid"
            />
            <ReportList title="Next steps" items={report.next_steps} tone="neutral" />
          </div>
        </div>
      ) : (
        <EmptyState
          icon="viva"
          title="No report yet"
          description="Answer at least one question before ending the session."
        />
      )}

      {turns.length ? (
        <ol className="viva-transcript mt-6">
          {turns.map((turn) => (
            <TranscriptItem key={turn.id} turn={turn} />
          ))}
        </ol>
      ) : null}
    </>
  )
}

function ReportList({
  title,
  items,
  tone,
}: {
  title: string
  items: string[]
  tone: 'good' | 'mid' | 'low' | 'neutral'
}) {
  return (
    <div className={`report-card is-${tone}`}>
      <h3 className="report-title">{title}</h3>
      {items.length ? (
        <ul>
          {items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      ) : (
        <p className="report-empty">Nothing recorded.</p>
      )}
    </div>
  )
}

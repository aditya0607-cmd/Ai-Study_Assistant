import { Link } from 'react-router-dom'
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { ApiError } from '../api/client'
import { EmptyState } from '../components/EmptyState'
import { ErrorNotice } from '../components/Feedback'
import { Icon } from '../components/Icon'
import { PageHeading } from '../components/PageHeading'
import { useDashboard } from '../hooks/useDashboard'
import { formatDateTime, formatNumber } from '../lib/format'

const activityIcon = {
  document: 'library',
  quiz: 'quiz',
  viva: 'viva',
  chat: 'study',
} as const

export function DashboardPage() {
  const dashboard = useDashboard()
  const data = dashboard.data

  return (
    <>
      <PageHeading
        eyebrow="Overview"
        title="Dashboard"
        description="Your real study numbers, pulled straight from the local database."
        actions={
          data ? (
            <div className="streak-pill">
              <Icon name="spark" className="h-4 w-4" />
              {data.stats.streak_days} day streak
            </div>
          ) : null
        }
      />

      {dashboard.isError ? (
        <ErrorNotice
          message={
            dashboard.error instanceof ApiError
              ? dashboard.error.message
              : 'Could not load the dashboard.'
          }
          onRetry={() => void dashboard.refetch()}
        />
      ) : null}

      {dashboard.isLoading ? (
        <div className="stat-grid">
          {[0, 1, 2, 3].map((item) => (
            <div key={item} className="stat-card">
              <div className="skeleton-line w-1/2" />
              <div className="skeleton-line mt-4 w-1/3" />
            </div>
          ))}
        </div>
      ) : null}

      {data && data.stats.documents_total === 0 && data.stats.quizzes_total === 0 ? (
        <EmptyState
          icon="bookOpen"
          title="Start with one document"
          description="Upload a PDF, slide deck, or notes file. Once it is indexed you can generate summaries, ask cited questions, take quizzes, and run a viva."
          action={
            <Link to="/library" className="primary-button">
              <Icon name="upload" className="h-4 w-4" />
              Go to the Library
            </Link>
          }
        />
      ) : null}

      {data ? (
        <>
          <section className="stat-grid" aria-label="Study statistics">
            <Stat
              label="Ready documents"
              value={String(data.stats.documents_ready)}
              detail={
                data.stats.documents_indexing
                  ? `${data.stats.documents_indexing} indexing`
                  : data.stats.documents_failed
                    ? `${data.stats.documents_failed} failed`
                    : 'all indexed'
              }
            />
            <Stat
              label="Quizzes taken"
              value={String(data.stats.quizzes_submitted)}
              detail={`${data.stats.quizzes_total} created`}
            />
            <Stat
              label="Average score"
              value={
                data.stats.average_score === null
                  ? '—'
                  : `${data.stats.average_score.toFixed(0)}%`
              }
              detail={
                data.stats.quizzes_submitted
                  ? 'across submitted quizzes'
                  : 'submit a quiz to see this'
              }
              tone={
                data.stats.average_score === null
                  ? undefined
                  : data.stats.average_score >= 80
                    ? 'good'
                    : data.stats.average_score >= 60
                      ? 'mid'
                      : 'low'
              }
            />
            <Stat
              label="Viva sessions"
              value={String(data.stats.viva_sessions)}
              detail={`${data.stats.viva_completed} completed`}
            />
          </section>

          <div className="dashboard-grid">
            <section className="panel">
              <div className="section-heading">
                <div>
                  <h2 className="section-title">Score trend</h2>
                  <p className="section-description">
                    Your last {data.score_trend.length || 0} submitted quizzes.
                  </p>
                </div>
              </div>
              {data.score_trend.length ? (
                <div className="chart-wrap">
                  <ResponsiveContainer width="100%" height={240}>
                    <LineChart data={data.score_trend}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                      <XAxis
                        dataKey="date"
                        tickFormatter={(value: string) =>
                          new Date(
                            value.endsWith('Z') ? value : `${value}Z`,
                          ).toLocaleDateString(undefined, {
                            month: 'short',
                            day: 'numeric',
                          })
                        }
                        stroke="var(--text-muted)"
                        fontSize={11}
                        tickLine={false}
                      />
                      <YAxis
                        domain={[0, 100]}
                        stroke="var(--text-muted)"
                        fontSize={11}
                        tickLine={false}
                        width={30}
                      />
                      <Tooltip
                        formatter={(value) => [`${Number(value).toFixed(0)}%`, 'Score']}
                        labelFormatter={(value) => formatDateTime(String(value))}
                        contentStyle={{
                          background: 'var(--surface)',
                          border: '1px solid var(--border)',
                          borderRadius: '0.5rem',
                          fontSize: '0.75rem',
                          color: 'var(--text-primary)',
                        }}
                      />
                      <Line
                        type="monotone"
                        dataKey="score"
                        stroke="var(--accent)"
                        strokeWidth={2.5}
                        dot={{ r: 3, fill: 'var(--accent)' }}
                        activeDot={{ r: 5 }}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <p className="panel-empty">Take a quiz and your trend will appear here.</p>
              )}
            </section>

            <section className="panel">
              <div className="section-heading">
                <div>
                  <h2 className="section-title">Weakest topics</h2>
                  <p className="section-description">Lowest quiz mastery first.</p>
                </div>
              </div>
              {data.weakest_topics.length ? (
                <ul className="mastery-list">
                  {data.weakest_topics.map((topic) => (
                    <li key={topic.topic} className="mastery-row">
                      <div className="mastery-label">
                        <span>{topic.topic}</span>
                        <span className="mastery-value">{topic.mastery.toFixed(0)}%</span>
                      </div>
                      <div className="progress-track">
                        <span
                          className="progress-fill is-low"
                          style={{ width: `${Math.max(topic.mastery, 2)}%` }}
                        />
                      </div>
                      <span className="mastery-caption">
                        {topic.correct} of {topic.attempts} correct
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="panel-empty">
                  Topic mastery appears after your first graded quiz.
                </p>
              )}
            </section>

            <section className="panel">
              <div className="section-heading">
                <div>
                  <h2 className="section-title">Mastery by topic</h2>
                  <p className="section-description">
                    Every graded question, grouped by topic.
                  </p>
                </div>
              </div>
              {data.mastery.length ? (
                <ul className="mastery-list">
                  {data.mastery.slice(0, 8).map((topic) => (
                    <li key={topic.topic} className="mastery-row">
                      <div className="mastery-label">
                        <span>{topic.topic}</span>
                        <span className="mastery-value">{topic.mastery.toFixed(0)}%</span>
                      </div>
                      <div className="progress-track">
                        <span
                          className={`progress-fill ${
                            topic.mastery >= 80
                              ? 'is-good'
                              : topic.mastery >= 60
                                ? 'is-mid'
                                : 'is-low'
                          }`}
                          style={{ width: `${Math.max(topic.mastery, 2)}%` }}
                        />
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="panel-empty">No graded topics yet.</p>
              )}
            </section>

            <section className="panel">
              <div className="section-heading">
                <div>
                  <h2 className="section-title">Recent activity</h2>
                  <p className="section-description">Newest first.</p>
                </div>
              </div>
              {data.recent_activity.length ? (
                <ul className="activity-list">
                  {data.recent_activity.map((item, index) => (
                    <li key={`${item.kind}-${index}`} className="activity-row">
                      <span className="activity-icon">
                        <Icon name={activityIcon[item.kind]} className="h-3.5 w-3.5" />
                      </span>
                      <div className="activity-copy">
                        <span className="activity-title">{item.title}</span>
                        {item.detail ? (
                          <span className="activity-detail">{item.detail}</span>
                        ) : null}
                      </div>
                      <span className="activity-time">
                        {formatDateTime(item.timestamp)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="panel-empty">Nothing yet — upload a document to begin.</p>
              )}
            </section>
          </div>

          <section className="panel llm-panel" aria-label="LLM usage">
            <div className="section-heading">
              <div>
                <h2 className="section-title">AI usage</h2>
                <p className="section-description">
                  Logged locally for every chat, embedding, and grading call.
                </p>
              </div>
              <span className="usage-total">
                {formatNumber(data.llm_usage.calls)} calls
              </span>
            </div>
            <div className="usage-summary">
              <span>{formatNumber(data.llm_usage.prompt_tokens)} prompt tokens</span>
              <span>
                {formatNumber(data.llm_usage.completion_tokens)} completion tokens
              </span>
              <span>{data.llm_usage.average_latency_ms.toFixed(0)} ms avg latency</span>
              <span>{data.llm_usage.failures} failed</span>
            </div>
            {data.llm_usage.by_model.length ? (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Model</th>
                      <th className="text-right">Calls</th>
                      <th className="text-right">Failed</th>
                      <th className="text-right">Tokens in</th>
                      <th className="text-right">Tokens out</th>
                      <th className="text-right">Avg ms</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.llm_usage.by_model.map((model) => (
                      <tr key={model.model}>
                        <td className="font-mono text-xs">{model.model}</td>
                        <td className="text-right">{formatNumber(model.calls)}</td>
                        <td className="text-right">{formatNumber(model.failures)}</td>
                        <td className="text-right">
                          {formatNumber(model.prompt_tokens)}
                        </td>
                        <td className="text-right">
                          {formatNumber(model.completion_tokens)}
                        </td>
                        <td className="text-right">
                          {model.average_latency_ms.toFixed(0)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="panel-empty">No model calls logged yet.</p>
            )}
          </section>
        </>
      ) : null}
    </>
  )
}

function Stat({
  label,
  value,
  detail,
  tone,
}: {
  label: string
  value: string
  detail: string
  tone?: 'good' | 'mid' | 'low'
}) {
  return (
    <div className="stat-card">
      <span className="stat-label">{label}</span>
      <span className={`stat-value${tone ? ` is-${tone}` : ''}`}>{value}</span>
      <span className="stat-detail">{detail}</span>
    </div>
  )
}

import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ApiError,
  getSummary,
  streamChatMessage,
  streamExplanation,
  streamSummary,
} from '../api/client'
import { CitationList } from '../components/CitationList'
import { DocumentSelect } from '../components/DocumentSelect'
import { EmptyState } from '../components/EmptyState'
import { ErrorNotice, Spinner } from '../components/Feedback'
import { Icon } from '../components/Icon'
import { Markdown } from '../components/Markdown'
import { PageHeading } from '../components/PageHeading'
import {
  useConversation,
  useConversations,
  useCreateConversation,
  useDeleteConversation,
} from '../hooks/useConversations'
import { useDocuments } from '../hooks/useDocuments'
import { formatDateTime } from '../lib/format'
import type { Citation, ExplainStyle, MessageOut } from '../types/api'

type Tab = 'summary' | 'explain' | 'chat'

const styles: Array<{ value: ExplainStyle; label: string }> = [
  { value: 'beginner', label: 'Beginner' },
  { value: 'exam-ready', label: 'Exam-ready' },
  { value: 'deep-dive', label: 'Deep dive' },
]

export function StudyPage() {
  const [params, setParams] = useSearchParams()
  const documents = useDocuments()
  const initial = params.get('document')
  const [documentId, setDocumentId] = useState<number | null>(
    initial ? Number(initial) : null,
  )
  const [tab, setTab] = useState<Tab>('summary')

  function chooseDocument(value: number | null) {
    setDocumentId(value)
    if (value === null) setParams({})
    else setParams({ document: String(value) })
  }

  return (
    <>
      <PageHeading
        eyebrow="Understand"
        title="Study"
        description="Turn indexed documents into summaries, tailored explanations, and cited answers."
      />

      <div className="study-toolbar">
        <DocumentSelect
          documents={documents.data?.documents ?? []}
          value={documentId}
          onChange={chooseDocument}
        />
        <div className="tab-list" role="tablist" aria-label="Study mode">
          {(['summary', 'explain', 'chat'] as Tab[]).map((item) => (
            <button
              key={item}
              type="button"
              role="tab"
              aria-selected={tab === item}
              className={`tab-button${tab === item ? ' is-active' : ''}`}
              onClick={() => setTab(item)}
            >
              {item === 'summary' ? 'Summary' : item === 'explain' ? 'Explain' : 'Chat'}
            </button>
          ))}
        </div>
      </div>

      {tab === 'summary' ? (
        <SummaryTab key={`summary-${documentId ?? 'none'}`} documentId={documentId} />
      ) : tab === 'explain' ? (
        <ExplainTab documentId={documentId} />
      ) : (
        <ChatTab
          key={`chat-${documentId ?? 'none'}`}
          documentId={documentId}
          documents={documents.data?.documents ?? []}
        />
      )}
    </>
  )
}

function SummaryTab({ documentId }: { documentId: number | null }) {
  const summary = useMemo(
    () => ({
      queryKey: ['summary', documentId],
      queryFn: () => getSummary(documentId as number),
      enabled: documentId !== null,
      retry: false,
    }),
    [documentId],
  )
  const cached = useQuery(summary)
  const queryClient = useQueryClient()
  const [content, setContent] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [running, setRunning] = useState(false)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => () => abortRef.current?.abort(), [])

  const shown = content ?? cached.data?.content ?? null

  async function generate(force: boolean) {
    if (documentId === null) return
    setRunning(true)
    setError(null)
    setStatus('Starting…')
    setContent('')
    const controller = new AbortController()
    abortRef.current = controller
    try {
      await streamSummary(
        documentId,
        force,
        {
          onEvent: (event, data) => {
            const payload = data as Record<string, unknown>
            if (event === 'status') setStatus(String(payload.message ?? ''))
            else if (event === 'delta')
              setContent((current) => (current ?? '') + String(payload.text ?? ''))
            else if (event === 'summary') {
              setContent(String(payload.content ?? ''))
              setStatus(null)
              void queryClient.invalidateQueries({ queryKey: ['summary', documentId] })
            } else if (event === 'error') {
              setError(String(payload.detail ?? 'Summary failed.'))
              setRunning(false)
            } else if (event === 'done') setStatus(null)
          },
        },
        controller.signal,
      )
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Summary failed.')
    } finally {
      setRunning(false)
    }
  }

  if (documentId === null) {
    return (
      <EmptyState
        icon="bookOpen"
        title="Choose a document"
        description="Select an indexed document above to read or generate its summary."
      />
    )
  }

  return (
    <section className="panel">
      <div className="section-heading">
        <div>
          <h2 className="section-title">Summary</h2>
          <p className="section-description">
            Cached after the first run. Long documents use map-reduce.
          </p>
        </div>
        <div className="action-row">
          {shown ? (
            <button
              type="button"
              className="secondary-button"
              onClick={() => void generate(true)}
              disabled={running}
            >
              {running ? <Spinner /> : null}
              Regenerate
            </button>
          ) : (
            <button
              type="button"
              className="primary-button"
              onClick={() => void generate(false)}
              disabled={running}
            >
              {running ? <Spinner /> : <Icon name="spark" className="h-4 w-4" />}
              Generate summary
            </button>
          )}
        </div>
      </div>

      {error ? <ErrorNotice message={error} /> : null}
      {status ? <p className="stream-status">{status}</p> : null}

      {shown ? <Markdown>{shown}</Markdown> : null}
      {!shown && !running && !error ? (
        <p className="panel-empty">
          No summary yet for this document. Generate one to get the key ideas and terms.
        </p>
      ) : null}
      {cached.isError && !(cached.error instanceof ApiError && cached.error.status === 404) ? (
        <ErrorNotice message="Could not check for an existing summary." />
      ) : null}
    </section>
  )
}

function ExplainTab({ documentId }: { documentId: number | null }) {
  const [topic, setTopic] = useState('')
  const [style, setStyle] = useState<ExplainStyle>('beginner')
  const [content, setContent] = useState('')
  const [citations, setCitations] = useState<Citation[]>([])
  const [error, setError] = useState<string | null>(null)
  const [running, setRunning] = useState(false)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => () => abortRef.current?.abort(), [])

  async function explain() {
    if (topic.trim().length < 2) {
      setError('Enter a topic first.')
      return
    }
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setRunning(true)
    setError(null)
    setContent('')
    setCitations([])
    try {
      await streamExplanation(
        { topic: topic.trim(), style, document_id: documentId },
        {
          onEvent: (event, data) => {
            const payload = data as Record<string, unknown>
            if (event === 'sources')
              setCitations((payload.citations as Citation[]) ?? [])
            else if (event === 'delta')
              setContent((current) => current + String(payload.text ?? ''))
            else if (event === 'error')
              setError(String(payload.detail ?? 'Explanation failed.'))
          },
        },
        controller.signal,
      )
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Explanation failed.')
    } finally {
      setRunning(false)
    }
  }

  return (
    <section className="panel">
      <div className="section-heading">
        <div>
          <h2 className="section-title">Explain a topic</h2>
          <p className="section-description">
            Grounded in your documents, with page or section citations.
          </p>
        </div>
      </div>

      <form
        className="inline-form"
        onSubmit={(event) => {
          event.preventDefault()
          void explain()
        }}
      >
        <div className="field grow">
          <label className="field-label" htmlFor="explain-topic">
            Topic
          </label>
          <input
            id="explain-topic"
            className="text-input"
            value={topic}
            onChange={(event) => setTopic(event.target.value)}
            placeholder="e.g. oxidative phosphorylation"
            maxLength={500}
          />
        </div>
        <div className="field">
          <span className="field-label">Style</span>
          <div className="segmented">
            {styles.map((item) => (
              <button
                key={item.value}
                type="button"
                className={`segmented-button${style === item.value ? ' is-active' : ''}`}
                onClick={() => setStyle(item.value)}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>
        <button type="submit" className="primary-button" disabled={running}>
          {running ? <Spinner /> : <Icon name="spark" className="h-4 w-4" />}
          Explain
        </button>
      </form>

      {error ? <ErrorNotice message={error} /> : null}
      {running && !content ? <p className="stream-status">Searching your documents…</p> : null}
      {content ? <Markdown>{content}</Markdown> : null}
      {content ? <CitationList citations={citations} /> : null}
      {!content && !running && !error ? (
        <p className="panel-empty">
          Ask for an explanation and choose how deep you want it to go.
        </p>
      ) : null}
    </section>
  )
}

function ChatTab({
  documentId,
  documents,
}: {
  documentId: number | null
  documents: Array<{ id: number; original_name: string }>
}) {
  const conversations = useConversations()
  const createConversation = useCreateConversation()
  const removeConversation = useDeleteConversation()
  const queryClient = useQueryClient()
  const [activeId, setActiveId] = useState<number | null>(null)
  const detail = useConversation(activeId)
  const [liveMessages, setLiveMessages] = useState<MessageOut[] | null>(null)
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const scrollRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    const node = scrollRef.current
    if (node) node.scrollTop = node.scrollHeight
  }, [liveMessages, pending])

  useEffect(() => () => abortRef.current?.abort(), [])

  const scoped = (conversations.data?.conversations ?? []).filter((conversation) =>
    documentId === null ? true : conversation.document_id === documentId,
  )
  const messages = liveMessages ?? detail.data?.messages ?? []

  function updateAssistant(
    updater: (message: MessageOut) => MessageOut,
    temporaryId: number,
  ) {
    setLiveMessages((current) =>
      (current ?? []).map((message) =>
        message.id === temporaryId ? updater(message) : message,
      ),
    )
  }

  async function send() {
    const content = draft.trim()
    if (!content || pending) return
    setPending(true)
    setError(null)
    setDraft('')
    const controller = new AbortController()
    abortRef.current = controller
    let conversationId = activeId
    let base = messages
    try {
      if (conversationId === null) {
        const created = await createConversation.mutateAsync({
          documentId,
          title: content.slice(0, 60),
        })
        conversationId = created.id
        base = []
        setActiveId(created.id)
      }
      const temporaryId = -Date.now()
      const placeholder: MessageOut = {
        id: temporaryId,
        role: 'assistant',
        content: '',
        citations: [],
        created_at: new Date().toISOString(),
      }
      setLiveMessages([...base, placeholder])

      await streamChatMessage(
        conversationId,
        content,
        {
          onEvent: (event, data) => {
            const payload = data as Record<string, unknown>
            if (event === 'user') {
              setLiveMessages((current) => {
                const list = current ?? []
                const index = list.findIndex((message) => message.id === temporaryId)
                const userMessage = payload as unknown as MessageOut
                if (index < 0) return [...list, userMessage]
                return [...list.slice(0, index), userMessage, ...list.slice(index)]
              })
            } else if (event === 'sources') {
              const list = (payload.citations as Citation[]) ?? []
              updateAssistant((message) => ({ ...message, citations: list }), temporaryId)
            } else if (event === 'delta') {
              updateAssistant(
                (message) => ({
                  ...message,
                  content: message.content + String(payload.text ?? ''),
                }),
                temporaryId,
              )
            } else if (event === 'done') {
              const final = payload as unknown as MessageOut
              setLiveMessages((current) =>
                (current ?? []).map((message) =>
                  message.id === temporaryId ? final : message,
                ),
              )
            } else if (event === 'error') {
              setError(String(payload.detail ?? 'Chat failed.'))
            }
          },
        },
        controller.signal,
      )
      void queryClient.invalidateQueries({ queryKey: ['conversations'] })
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Chat failed.')
      setLiveMessages((current) =>
        (current ?? []).filter((message) => message.content.trim().length > 0),
      )
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="chat-layout">
      <aside className="chat-sidebar panel">
        <div className="section-heading">
          <div>
            <h2 className="section-title">Chats</h2>
            <p className="section-description">
              {documentId === null
                ? 'Across all documents'
                : documents.find((item) => item.id === documentId)?.original_name ??
                  'Selected document'}
            </p>
          </div>
        </div>
        <button
          type="button"
          className="secondary-button w-full"
          onClick={() => {
            setActiveId(null)
            setLiveMessages(null)
            setDraft('')
          }}
        >
          <Icon name="spark" className="h-4 w-4" />
          New chat
        </button>
        <ul className="conversation-list">
          {scoped.map((conversation) => (
            <li key={conversation.id}>
              <button
                type="button"
                className={`conversation-row${activeId === conversation.id ? ' is-active' : ''}`}
                onClick={() => {
                  setActiveId(conversation.id)
                  setLiveMessages(null)
                  setError(null)
                }}
              >
                <span className="conversation-title">{conversation.title}</span>
                <span className="conversation-meta">
                  {conversation.message_count} messages
                </span>
              </button>
              <button
                type="button"
                className="conversation-delete"
                aria-label={`Delete chat ${conversation.title}`}
                onClick={() => {
                  if (window.confirm('Delete this chat?')) {
                    removeConversation.mutate(conversation.id)
                    if (activeId === conversation.id) {
                      setActiveId(null)
                      setLiveMessages(null)
                    }
                  }
                }}
              >
                ×
              </button>
            </li>
          ))}
          {!scoped.length ? (
            <li className="conversation-empty">No saved chats yet.</li>
          ) : null}
        </ul>
      </aside>

      <section className="chat-main panel">
        <div className="chat-messages" ref={scrollRef}>
          {activeId === null && messages.length === 0 ? (
            <div className="chat-welcome">
              <span className="empty-icon">
                <Icon name="study" className="h-5 w-5" />
              </span>
              <h3 className="empty-title">Ask your documents</h3>
              <p className="empty-description">
                Answers are grounded in retrieved passages and saved with their sources.
              </p>
            </div>
          ) : null}
          {messages.map((message) => (
            <article key={message.id} className={`chat-message is-${message.role}`}>
              <span className="chat-role">{message.role === 'user' ? 'You' : 'Tutor'}</span>
              {message.role === 'assistant' ? (
                message.content ? (
                  <Markdown>{message.content}</Markdown>
                ) : (
                  <p className="stream-status">Thinking…</p>
                )
              ) : (
                <p className="chat-user-text">{message.content}</p>
              )}
              {message.role === 'assistant' ? (
                <CitationList citations={message.citations} compact />
              ) : null}
            </article>
          ))}
          {pending && !messages.some((message) => message.role === 'assistant' && !message.content) ? (
            <p className="stream-status">Thinking…</p>
          ) : null}
        </div>

        {error ? <ErrorNotice message={error} /> : null}

        <form
          className="chat-composer"
          onSubmit={(event) => {
            event.preventDefault()
            void send()
          }}
        >
          <textarea
            className="text-input chat-input"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Ask about a concept, a page, or how ideas connect…"
            rows={2}
            maxLength={8000}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault()
                void send()
              }
            }}
          />
          <button type="submit" className="primary-button" disabled={pending}>
            {pending ? <Spinner /> : <Icon name="arrow" className="h-4 w-4" />}
            Send
          </button>
        </form>
        {detail.data ? (
          <p className="chat-updated">
            Last updated {formatDateTime(detail.data.updated_at)}
          </p>
        ) : null}
      </section>
    </div>
  )
}

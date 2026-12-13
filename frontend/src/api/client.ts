import type {
  Citation,
  ConversationDetail,
  ConversationListResponse,
  DashboardResponse,
  DocumentListResponse,
  DocumentOut,
  ExplainRequest,
  HealthResponse,
  QuizCreate,
  QuizListResponse,
  QuizOut,
  QuizResult,
  SummaryOut,
  UploadResponse,
  VivaAnswerResponse,
  VivaCreate,
  VivaHintResponse,
  VivaListResponse,
  VivaSessionDetail,
  VivaSessionOut,
  VivaSkipResponse,
} from '../types/api'

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '/api'

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function joinUrl(base: string, path: string): string {
  const trimmedBase = base.replace(/\/+$/, '')
  const trimmedPath = path.replace(/^\/+/, '')
  return `${trimmedBase}/${trimmedPath}`
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(joinUrl(API_BASE, path), {
      headers: { Accept: 'application/json', ...init?.headers },
      ...init,
    })
  } catch {
    throw new ApiError(
      'Cannot reach the API. Is the FastAPI server running on port 8000?',
      0,
    )
  }

  if (!response.ok) {
    let detail = `Request failed with status ${response.status}.`
    try {
      const body = (await response.json()) as { detail?: unknown }
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      // Non-JSON error body; keep the generic message.
    }
    throw new ApiError(detail, response.status)
  }

  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

function postJson<T>(path: string, body: unknown): Promise<T> {
  return apiFetch<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function getHealth(): Promise<HealthResponse> {
  return apiFetch<HealthResponse>('/health')
}

// Documents ---------------------------------------------------------------

export function listDocuments(): Promise<DocumentListResponse> {
  return apiFetch<DocumentListResponse>('/documents')
}

export function getDocument(id: number): Promise<DocumentOut> {
  return apiFetch<DocumentOut>(`/documents/${id}`)
}

export function uploadDocument(file: File): Promise<UploadResponse> {
  const form = new FormData()
  form.append('file', file)
  return apiFetch<UploadResponse>('/documents', { method: 'POST', body: form })
}

export function deleteDocument(id: number): Promise<void> {
  return apiFetch<void>(`/documents/${id}`, { method: 'DELETE' })
}

export function reindexDocument(id: number): Promise<DocumentOut> {
  return apiFetch<DocumentOut>(`/documents/${id}/reindex`, { method: 'POST' })
}

// Summaries and explanations ---------------------------------------------

export function getSummary(documentId: number): Promise<SummaryOut> {
  return apiFetch<SummaryOut>(`/documents/${documentId}/summary`)
}

export function generateSummary(
  documentId: number,
  force = false,
): Promise<SummaryOut> {
  return postJson<SummaryOut>(`/documents/${documentId}/summary`, { force })
}

export function getDashboard(): Promise<DashboardResponse> {
  return apiFetch<DashboardResponse>('/dashboard')
}

export interface SseHandlers {
  onEvent: (event: string, data: unknown) => void
}

async function streamRequest(
  path: string,
  init: RequestInit,
  handlers: SseHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response
  try {
    response = await fetch(joinUrl(API_BASE, path), {
      ...init,
      headers: { Accept: 'text/event-stream', ...init.headers },
      signal,
    })
  } catch (error) {
    if ((error as Error).name === 'AbortError') return
    throw new ApiError(
      'Cannot reach the API. Is the FastAPI server running on port 8000?',
      0,
    )
  }

  if (!response.ok) {
    let detail = `Request failed with status ${response.status}.`
    try {
      const body = (await response.json()) as { detail?: unknown }
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      // Keep generic message.
    }
    throw new ApiError(detail, response.status)
  }
  if (!response.body) {
    throw new ApiError('The browser could not read the response stream.', 0)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let boundary = buffer.search(/\r?\n\r?\n/)
      while (boundary >= 0) {
        const raw = buffer.slice(0, boundary)
        buffer = buffer.slice(boundary + (buffer[boundary] === '\r' ? 4 : 2))
        dispatch(raw, handlers.onEvent)
        boundary = buffer.search(/\r?\n\r?\n/)
      }
    }
    if (buffer.trim()) dispatch(buffer, handlers.onEvent)
  } catch (error) {
    if ((error as Error).name !== 'AbortError') throw error
  } finally {
    reader.releaseLock()
  }
}

function dispatch(
  raw: string,
  onEvent: (event: string, data: unknown) => void,
): void {
  let event = 'message'
  const dataLines: string[] = []
  for (const line of raw.split(/\r?\n/)) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).replace(/^ /, ''))
  }
  if (!dataLines.length && event === 'message') return
  let data: unknown = null
  try {
    data = JSON.parse(dataLines.join('\n') || '{}')
  } catch {
    data = dataLines.join('\n')
  }
  onEvent(event, data)
}

export function streamSummary(
  documentId: number,
  force: boolean,
  handlers: SseHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const query = force ? '?force=true' : ''
  return streamRequest(
    `/documents/${documentId}/summary/stream${query}`,
    { method: 'GET' },
    handlers,
    signal,
  )
}

export function streamExplanation(
  body: ExplainRequest,
  handlers: SseHandlers,
  signal?: AbortSignal,
): Promise<void> {
  return streamRequest(
    '/study/explain',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    handlers,
    signal,
  )
}

// Conversations -----------------------------------------------------------

export function listConversations(): Promise<ConversationListResponse> {
  return apiFetch<ConversationListResponse>('/conversations')
}

export function getConversation(id: number): Promise<ConversationDetail> {
  return apiFetch<ConversationDetail>(`/conversations/${id}`)
}

export function createConversation(
  documentId: number | null,
  title?: string,
): Promise<ConversationDetail> {
  return postJson<ConversationDetail>('/conversations', {
    document_id: documentId,
    title: title ?? null,
  })
}

export function deleteConversation(id: number): Promise<void> {
  return apiFetch<void>(`/conversations/${id}`, { method: 'DELETE' })
}

export interface ChatStreamHandlers extends SseHandlers {
  onCitations?: (citations: Citation[]) => void
}

export function streamChatMessage(
  conversationId: number,
  content: string,
  handlers: ChatStreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  return streamRequest(
    `/conversations/${conversationId}/messages`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content }),
    },
    handlers,
    signal,
  )
}

// Quizzes -----------------------------------------------------------------

export function listQuizzes(): Promise<QuizListResponse> {
  return apiFetch<QuizListResponse>('/quizzes')
}

export function getQuiz(id: number): Promise<QuizOut> {
  return apiFetch<QuizOut>(`/quizzes/${id}`)
}

export function getQuizResult(id: number): Promise<QuizResult> {
  return apiFetch<QuizResult>(`/quizzes/${id}/result`)
}

export function createQuiz(body: QuizCreate): Promise<QuizOut> {
  return postJson<QuizOut>('/quizzes', body)
}

export function submitQuiz(
  id: number,
  answers: Array<{ question_id: number; answer: string }>,
): Promise<QuizResult> {
  return postJson<QuizResult>(`/quizzes/${id}/submit`, { answers })
}

export function retryQuiz(id: number, questionCount?: number): Promise<QuizOut> {
  return postJson<QuizOut>(`/quizzes/${id}/retry`, {
    question_count: questionCount ?? null,
  })
}

export function deleteQuiz(id: number): Promise<void> {
  return apiFetch<void>(`/quizzes/${id}`, { method: 'DELETE' })
}

// Viva --------------------------------------------------------------------

export function listVivaSessions(): Promise<VivaListResponse> {
  return apiFetch<VivaListResponse>('/viva')
}

export function getVivaSession(id: number): Promise<VivaSessionDetail> {
  return apiFetch<VivaSessionDetail>(`/viva/${id}`)
}

export function startViva(body: VivaCreate): Promise<VivaSessionOut> {
  return postJson<VivaSessionOut>('/viva', body)
}

export function answerViva(id: number, answer: string): Promise<VivaAnswerResponse> {
  return postJson<VivaAnswerResponse>(`/viva/${id}/answer`, { answer })
}

export function hintViva(id: number): Promise<VivaHintResponse> {
  return postJson<VivaHintResponse>(`/viva/${id}/hint`, {})
}

export function skipViva(id: number): Promise<VivaSkipResponse> {
  return postJson<VivaSkipResponse>(`/viva/${id}/skip`, {})
}

export function endViva(
  id: number,
): Promise<{ session_status: string; report: VivaSessionDetail['report'] }> {
  return postJson(`/viva/${id}/end`, {})
}

export function deleteViva(id: number): Promise<void> {
  return apiFetch<void>(`/viva/${id}`, { method: 'DELETE' })
}

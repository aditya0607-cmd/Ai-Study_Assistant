import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'

const healthResponse = {
  status: 'ok',
  version: '0.1.0',
  database: 'ok',
  key_configured: false,
  models: {
    main: 'deepseek-ai/deepseek-v4.1-flash',
    fast: 'nvidia/nemotron-3.5-lightning-30b-a3b',
    fallback: 'z-ai/glm-5.3-flash',
    embedding: 'nvidia/nemotron-3.5-embed-1b',
  },
}

const emptyDashboard = {
  stats: {
    documents_total: 0,
    documents_ready: 0,
    documents_indexing: 0,
    documents_failed: 0,
    quizzes_total: 0,
    quizzes_submitted: 0,
    average_score: null,
    viva_sessions: 0,
    viva_completed: 0,
    conversations: 0,
    streak_days: 0,
  },
  score_trend: [],
  mastery: [],
  weakest_topics: [],
  recent_activity: [],
  llm_usage: {
    calls: 0,
    failures: 0,
    prompt_tokens: 0,
    completion_tokens: 0,
    average_latency_ms: 0,
    by_model: [],
  },
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

type FetchOverride = (url: string) => Promise<Response> | Response | undefined

function stubApi(override?: FetchOverride) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      const custom = override?.(url)
      if (custom) return custom
      if (url.includes('/api/health')) return json(healthResponse)
      if (url.includes('/api/dashboard')) return json(emptyDashboard)
      if (url.includes('/api/documents')) return json({ documents: [], total: 0 })
      if (url.includes('/api/quizzes')) return json({ quizzes: [] })
      if (url.includes('/api/viva')) return json({ sessions: [] })
      if (url.includes('/api/conversations')) return json({ conversations: [] })
      throw new Error(`Unexpected request: ${url}`)
    }),
  )
}

function renderApp(initialPath = '/') {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialPath]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  window.localStorage.clear()
  stubApi()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('app shell', () => {
  it('shows configuration status and navigates between pages', async () => {
    const user = userEvent.setup()
    renderApp()

    expect(
      await screen.findByRole('heading', { name: 'Dashboard' }, { timeout: 5000 }),
    ).toBeInTheDocument()
    expect(await screen.findByText('AI setup needed')).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: /^Library$/ }))
    expect(
      await screen.findByRole('heading', { name: 'Library' }),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: /^Quiz$/ }))
    expect(
      await screen.findByRole('heading', { name: 'Quiz' }),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: /^Viva$/ }))
    expect(
      await screen.findByRole('heading', { name: 'Viva' }),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: /^Study$/ }))
    expect(
      await screen.findByRole('heading', { name: 'Study' }),
    ).toBeInTheDocument()
  })

  it('toggles dark mode', async () => {
    const user = userEvent.setup()
    renderApp()
    const toggle = screen.getByRole('button', { name: 'Switch to dark theme' })
    await user.click(toggle)

    expect(document.documentElement).toHaveClass('dark')
    expect(
      screen.getByRole('button', { name: 'Switch to light theme' }),
    ).toBeInTheDocument()
    expect(window.localStorage.getItem('theme')).toBe('dark')
  })

  it('shows an API error and lets the user retry the connection', async () => {
    const user = userEvent.setup()
    let attempts = 0
    stubApi((url) => {
      if (!url.includes('/api/health')) return undefined
      attempts += 1
      if (attempts <= 2) throw new Error('offline')
      return json({ ...healthResponse, key_configured: true })
    })
    renderApp()

    expect(await screen.findByText('API offline', {}, { timeout: 5000 })).toBeInTheDocument()
    expect(
      screen.getByText(/backend on port 8000 is not responding/i),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Retry connection' }))

    expect(await screen.findByText('Workspace connected')).toBeInTheDocument()
  })
})

describe('empty workspace', () => {
  it('shows an empty dashboard with a path into the library', async () => {
    renderApp()
    expect(
      await screen.findByText('Start with one document'),
    ).toBeInTheDocument()
    expect(screen.getByText(/day streak/)).toBeInTheDocument()
  })

  it('shows the library privacy notice and empty state', async () => {
    renderApp('/library')
    expect(await screen.findByText('Your library is empty')).toBeInTheDocument()
    expect(screen.getByText(/uploaded text/i)).toBeInTheDocument()
    expect(
      screen.getByText(/Do not upload private or sensitive documents/i),
    ).toBeInTheDocument()
  })

  it('offers quiz generation defaults', async () => {
    renderApp('/quiz')
    expect(
      await screen.findByRole('heading', { name: 'Create a quiz' }),
    ).toBeInTheDocument()
    expect(screen.getByLabelText(/Questions:/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Generate quiz/ })).toBeInTheDocument()
    expect(
      await screen.findByText('No quizzes yet. Generate your first one above.'),
    ).toBeInTheDocument()
  })
})

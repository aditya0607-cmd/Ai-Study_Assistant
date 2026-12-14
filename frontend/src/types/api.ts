export interface ModelConfig {
  main: string
  fast: string
  fallback: string
  embedding: string
}

export interface HealthResponse {
  status: 'ok' | 'degraded'
  version: string
  database: 'ok' | 'error'
  key_configured: boolean
  models: ModelConfig
}

export type NavIcon =
  | 'dashboard'
  | 'library'
  | 'study'
  | 'quiz'
  | 'viva'
  | 'menu'
  | 'close'
  | 'sun'
  | 'moon'
  | 'spark'
  | 'arrow'
  | 'bookOpen'
  | 'upload'
  | 'arrowUpRight'

export type DocumentStatus = 'queued' | 'processing' | 'ready' | 'failed'

export interface DocumentOut {
  id: number
  original_name: string
  file_type: string
  size_bytes: number
  status: DocumentStatus
  error_message: string | null
  page_count: number
  char_count: number
  chunk_count: number
  embedded_count: number
  topics: string[]
  created_at: string
  updated_at: string
  indexed_at: string | null
}

export interface DocumentListResponse {
  documents: DocumentOut[]
  total: number
}

export interface UploadResponse {
  document: DocumentOut
  duplicate: boolean
  message: string
}

export interface Citation {
  document_id: number
  document_name: string
  locator: string
  page: number | null
  snippet: string
  score: number | null
}

export interface SummaryOut {
  document_id: number
  content: string
  model: string
  created_at: string
  cached: boolean
}

export type ExplainStyle = 'beginner' | 'exam-ready' | 'deep-dive'

export interface ExplainRequest {
  topic: string
  style: ExplainStyle
  document_id?: number | null
}

export interface MessageOut {
  id: number
  role: 'user' | 'assistant'
  content: string
  citations: Citation[]
  created_at: string
}

export interface ConversationOut {
  id: number
  document_id: number | null
  title: string
  created_at: string
  updated_at: string
  message_count: number
}

export interface ConversationDetail extends ConversationOut {
  messages: MessageOut[]
}

export interface ConversationListResponse {
  conversations: ConversationOut[]
}

export interface DashboardStats {
  documents_total: number
  documents_ready: number
  documents_indexing: number
  documents_failed: number
  quizzes_total: number
  quizzes_submitted: number
  average_score: number | null
  viva_sessions: number
  viva_completed: number
  conversations: number
  streak_days: number
}

export interface ScorePoint {
  date: string
  score: number
  quiz_id: number
}

export interface TopicMastery {
  topic: string
  attempts: number
  correct: number
  mastery: number
}

export interface RecentActivity {
  kind: 'document' | 'quiz' | 'viva' | 'chat'
  title: string
  detail: string | null
  timestamp: string
}

export interface ModelUsage {
  model: string
  calls: number
  failures: number
  prompt_tokens: number
  completion_tokens: number
  average_latency_ms: number
}

export interface LLMUsage {
  calls: number
  failures: number
  prompt_tokens: number
  completion_tokens: number
  average_latency_ms: number
  by_model: ModelUsage[]
}

export interface DashboardResponse {
  stats: DashboardStats
  score_trend: ScorePoint[]
  mastery: TopicMastery[]
  weakest_topics: TopicMastery[]
  recent_activity: RecentActivity[]
  llm_usage: LLMUsage
}

export type QuestionType = 'mcq' | 'true_false' | 'short_answer'
export type Difficulty = 'easy' | 'medium' | 'hard'
export type QuizStatus = 'ready' | 'submitted'

export interface QuizCreate {
  document_id?: number | null
  topic?: string | null
  difficulty: Difficulty
  question_count: number
  types: QuestionType[]
}

export interface PublicQuestion {
  id: number
  ordinal: number
  question_type: QuestionType
  prompt: string
  options: string[]
  topic: string
  difficulty: Difficulty
  points: number
  source_locator: string | null
}

export interface QuizSummary {
  id: number
  document_id: number | null
  source_document_name: string | null
  topic: string | null
  difficulty: string
  question_count: number
  types: string[]
  status: QuizStatus
  error_message: string | null
  parent_quiz_id: number | null
  score: number | null
  submitted_at: string | null
  created_at: string
}

export interface QuizOut extends QuizSummary {
  questions: PublicQuestion[]
}

export interface QuizListResponse {
  quizzes: QuizSummary[]
}

export interface GradedQuestion extends PublicQuestion {
  user_answer: string
  is_correct: boolean
  awarded_points: number
  max_points: number
  feedback: string | null
  correct_answer: string
  explanation: string
  rubric: string | null
  graded_by: 'code' | 'llm'
}

export interface QuizResult extends QuizSummary {
  questions: GradedQuestion[]
  correct_count: number
  total_points: number
  awarded_points: number
}

export type Rating = 'strong' | 'partial' | 'weak'

export interface VivaCreate {
  document_id?: number | null
  topic?: string | null
  difficulty: Difficulty
}

export interface VivaQuestion {
  turn_id: number
  ordinal: number
  question: string
  topic: string
  difficulty: Difficulty
  source_locator: string | null
  hint_used: boolean
}

export interface VivaSessionSummary {
  id: number
  document_id: number | null
  source_document_name: string | null
  topic: string | null
  difficulty: string
  current_difficulty: string
  status: 'active' | 'completed'
  turn_count: number
  started_at: string
  ended_at: string | null
}

export interface VivaSessionOut extends VivaSessionSummary {
  question: VivaQuestion | null
  max_turns: number
}

export interface VivaTurnOut {
  id: number
  ordinal: number
  question: string
  topic: string
  difficulty: string
  answer_text: string | null
  rating: Rating | null
  feedback: string | null
  gap: string | null
  hint_used: boolean
  hint: string | null
  source_locator: string | null
  answered_at: string | null
}

export interface VivaSessionDetail extends VivaSessionSummary {
  turns: VivaTurnOut[]
  report: VivaReport | null
}

export interface VivaReport {
  overall: string
  strengths: string[]
  gaps: string[]
  topics_to_review: string[]
  next_steps: string[]
}

export interface VivaListResponse {
  sessions: VivaSessionSummary[]
}

export interface VivaAnswerResponse {
  feedback: { rating: Rating; feedback: string; gap: string }
  next_question: VivaQuestion | null
  session_status: 'active' | 'completed'
  report: VivaReport | null
}

export interface VivaSkipResponse {
  next_question: VivaQuestion | null
  session_status: 'active' | 'completed'
  report: VivaReport | null
}

export interface VivaHintResponse {
  hint: string
  hint_used: boolean
}

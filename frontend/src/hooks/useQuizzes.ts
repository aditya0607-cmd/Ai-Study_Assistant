import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createQuiz,
  deleteQuiz,
  getQuiz,
  getQuizResult,
  listQuizzes,
  retryQuiz,
  submitQuiz,
} from '../api/client'
import type { QuizCreate } from '../types/api'

export function useQuizzes() {
  return useQuery({ queryKey: ['quizzes'], queryFn: listQuizzes })
}

export function useQuiz(id: number | null) {
  return useQuery({
    queryKey: ['quiz', id],
    queryFn: () => getQuiz(id as number),
    enabled: id !== null,
  })
}

export function useQuizResult(id: number | null) {
  return useQuery({
    queryKey: ['quiz-result', id],
    queryFn: () => getQuizResult(id as number),
    enabled: id !== null,
  })
}

export function useCreateQuiz() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: QuizCreate) => createQuiz(body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['quizzes'] })
    },
  })
}

export function useSubmitQuiz() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      id,
      answers,
    }: {
      id: number
      answers: Array<{ question_id: number; answer: string }>
    }) => submitQuiz(id, answers),
    onSuccess: (result) => {
      queryClient.setQueryData(['quiz-result', result.id], result)
      void queryClient.invalidateQueries({ queryKey: ['quizzes'] })
      void queryClient.invalidateQueries({ queryKey: ['quiz', result.id] })
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
  })
}

export function useRetryQuiz() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, questionCount }: { id: number; questionCount?: number }) =>
      retryQuiz(id, questionCount),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['quizzes'] })
    },
  })
}

export function useDeleteQuiz() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: deleteQuiz,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['quizzes'] })
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
  })
}

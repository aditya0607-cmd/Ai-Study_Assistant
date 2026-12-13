import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  answerViva,
  deleteViva,
  endViva,
  getVivaSession,
  hintViva,
  listVivaSessions,
  skipViva,
  startViva,
} from '../api/client'
import type { VivaCreate } from '../types/api'

export function useVivaSessions() {
  return useQuery({ queryKey: ['viva'], queryFn: listVivaSessions })
}

export function useVivaSession(id: number | null) {
  return useQuery({
    queryKey: ['viva-session', id],
    queryFn: () => getVivaSession(id as number),
    enabled: id !== null,
  })
}

function invalidate(queryClient: ReturnType<typeof useQueryClient>) {
  void queryClient.invalidateQueries({ queryKey: ['viva'] })
  void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
}

export function useStartViva() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: VivaCreate) => startViva(body),
    onSuccess: () => invalidate(queryClient),
  })
}

export function useAnswerViva() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, answer }: { id: number; answer: string }) =>
      answerViva(id, answer),
    onSuccess: (_result, variables) => {
      void queryClient.invalidateQueries({
        queryKey: ['viva-session', variables.id],
      })
      invalidate(queryClient)
    },
  })
}

export function useHintViva() {
  return useMutation({
    mutationFn: (id: number) => hintViva(id),
  })
}

export function useSkipViva() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => skipViva(id),
    onSuccess: (_result, id) => {
      void queryClient.invalidateQueries({ queryKey: ['viva-session', id] })
      invalidate(queryClient)
    },
  })
}

export function useEndViva() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => endViva(id),
    onSuccess: (_result, id) => {
      void queryClient.invalidateQueries({ queryKey: ['viva-session', id] })
      invalidate(queryClient)
    },
  })
}

export function useDeleteViva() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: deleteViva,
    onSuccess: () => invalidate(queryClient),
  })
}

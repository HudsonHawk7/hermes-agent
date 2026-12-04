import { createCronTriggerController } from '@hermes/shared'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useMemo, useRef, useState } from 'react'

import { pluginRest } from '@/api/plugins'
import { jobTitle } from '@/app/cron/job-state'
import { getCronJobRuns, getCronJobs, pauseCronJob, resumeCronJob, triggerCronJob } from '@/hermes'
import type { KanbanBoard } from '@/plugins/kanban/types'
import { notify, notifyError } from '@/store/notifications'
import type { CronJob } from '@/types/cron'

/** Per-bot routine list. The profile is part of the key, so switching bots
 *  never shows another bot's jobs. */
export function routineJobsKey(profile: string) {
  return ['routine-jobs', profile] as const
}

export function useRoutineJobs(profile: string) {
  return useQuery({
    queryFn: () => getCronJobs(profile),
    queryKey: routineJobsKey(profile),
    // A change made on /cron must show here on the next open.
    staleTime: 0
  })
}

export function routineRunsKey(profile: string, jobId: string) {
  return ['routine-runs', profile, jobId] as const
}

export function useRoutineRuns(profile: string, jobId: null | string) {
  return useQuery({
    enabled: jobId !== null,
    queryFn: () => getCronJobRuns(jobId ?? '', 20, { profile }),
    queryKey: routineRunsKey(profile, jobId ?? ''),
    staleTime: 0
  })
}

/** The switch flips at once and goes back if the server refuses. Every request
 *  names the OWNING profile, so a bot opened while the sidebar sits on another
 *  profile still pauses its own job (AC 5). */
export function useRoutineToggle(profile: string, failureMessage: string) {
  const queryClient = useQueryClient()
  const [pending, setPending] = useState<ReadonlySet<string>>(() => new Set())
  const inFlight = useRef(new Set<string>())

  const toggle = useCallback(
    async (job: CronJob) => {
      if (inFlight.current.has(job.id)) {
        return
      }

      inFlight.current.add(job.id)
      setPending(current => new Set(current).add(job.id))

      const enabled = !job.enabled

      queryClient.setQueryData<CronJob[]>(routineJobsKey(profile), jobs =>
        jobs?.map(row => (row.id === job.id ? { ...row, enabled } : row))
      )

      try {
        const saved = enabled
          ? await resumeCronJob(job.id, { profile })
          : await pauseCronJob(job.id, { profile })

        queryClient.setQueryData<CronJob[]>(routineJobsKey(profile), jobs =>
          jobs?.map(row => (row.id === job.id ? { ...row, ...saved } : row))
        )
      } catch (error) {
        notifyError(error, failureMessage)
      } finally {
        inFlight.current.delete(job.id)
        setPending(current => {
          const next = new Set(current)
          next.delete(job.id)

          return next
        })
        // The server's answer is the truth either way; a failed toggle must not
        // leave the optimistic flip behind.
        await queryClient.invalidateQueries({ queryKey: routineJobsKey(profile) })
      }
    },
    [failureMessage, profile, queryClient]
  )

  return { pending, toggle }
}

/** "Run again" shares the cron page's trigger controller, so a second tap
 *  while one fire is in flight is dropped instead of double-scheduling. */
export function useRoutineTrigger(profile: string, failureMessage: string, queuedMessage: string) {
  const queryClient = useQueryClient()
  const [running, setRunning] = useState<ReadonlySet<string>>(() => new Set())

  const controller = useMemo(
    () =>
      createCronTriggerController((key, isRunning) => {
        setRunning(current => {
          const next = new Set(current)

          if (isRunning) {
            next.add(key)
          } else {
            next.delete(key)
          }

          return next
        })
      }),
    []
  )

  const run = useCallback(
    async (job: CronJob) => {
      try {
        const outcome = await controller.run(job.id, () => triggerCronJob(job.id, { profile }))

        if (outcome.started) {
          notify({ kind: 'success', title: queuedMessage, message: jobTitle(job) })
        }
      } catch (error) {
        notifyError(error, failureMessage)
      } finally {
        await queryClient.invalidateQueries({ queryKey: routineJobsKey(profile) })
        await queryClient.invalidateQueries({ queryKey: routineRunsKey(profile, job.id) })
      }
    },
    [controller, failureMessage, profile, queryClient, queuedMessage]
  )

  return { run, running }
}

export function cardTitlesKey(ids: readonly string[]) {
  return ['routine-card-titles', [...ids].sort().join(',')] as const
}

/** Titles for the cards a run's output named, read off the kanban board. A
 *  board that is disabled or unreachable yields no titles, and the chip says
 *  "card not found" rather than guessing one. */
export async function fetchCardTitles(ids: readonly string[]): Promise<Record<string, string>> {
  const board = await pluginRest<KanbanBoard>('kanban', '/board')
  const wanted = new Set(ids)
  const titles: Record<string, string> = {}

  for (const column of board.columns ?? []) {
    for (const task of column.tasks ?? []) {
      if (wanted.has(task.id) && typeof task.title === 'string') {
        titles[task.id] = task.title
      }
    }
  }

  return titles
}

export function useCardTitles(ids: readonly string[]) {
  return useQuery({
    enabled: ids.length > 0,
    queryFn: () => fetchCardTitles(ids),
    queryKey: cardTitlesKey(ids),
    retry: false,
    staleTime: 60_000
  })
}

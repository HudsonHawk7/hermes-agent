import { jobState, jobTitle } from '@/app/cron/job-state'
import { describeCronSchedule } from '@/app/cron/schedule-description'
import type { Translations } from '@/i18n/types'
import type { CronJob } from '@/types/cron'
import type { SessionInfo } from '@/types/hermes'

/** The two states the bot page shows. `disabled` reads as paused: both mean the
 *  scheduler will not fire the job until a human turns it back on. */
export type RoutineState = 'active' | 'paused'

export function routineState(job: CronJob): RoutineState {
  const state = jobState(job)

  return state === 'paused' || state === 'disabled' ? 'paused' : 'active'
}

/** A red dot means the last fire failed. The backend states that three ways
 *  (`state: 'error'`, `last_error`, or the latest execution's status), and any
 *  one of them is enough — a stale `last_error` must not hide a fresh failure. */
export function routineLastRunFailed(job: CronJob): boolean {
  if (jobState(job) === 'error') {
    return true
  }

  if ((job.last_error ?? '').trim() !== '') {
    return true
  }

  const status = job.latest_execution?.status

  return status === 'failed' || status === 'missed'
}

/** Plain words first, then the backend's own description, then the raw
 *  expression. A form the describer cannot read keeps the backend sentence
 *  rather than inventing one. */
export function routineScheduleText(job: CronJob, copy: Translations['cron']): string {
  const expr = (job.schedule?.expr ?? '').trim()
  const described = expr === '' ? null : describeCronSchedule(expr, copy)

  return described ?? ((job.schedule_display ?? '').trim() || expr)
}

export interface RoutineWhenWords {
  routineToday: string
  routineTomorrow: string
  routineYesterday: string
}

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
}

function toDate(value: null | number | string | undefined): Date | null {
  if (value == null || value === '') {
    return null
  }

  // Run rows carry epoch seconds; job fields carry ISO strings.
  const date = typeof value === 'number' ? new Date(value * 1000) : new Date(value)

  return Number.isNaN(date.getTime()) ? null : date
}

/** "today 1:00 PM", "tomorrow 8:00 AM", "yesterday 4:30 PM", else a short date. */
export function formatRoutineWhen(
  value: null | number | string | undefined,
  copy: RoutineWhenWords,
  now = new Date()
): null | string {
  const date = toDate(value)

  if (date === null) {
    return null
  }

  const dayDelta = Math.round((startOfDay(date) - startOfDay(now)) / 86_400_000)
  const time = date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })

  if (dayDelta === 0) {
    return `${copy.routineToday} ${time}`
  }

  if (dayDelta === 1) {
    return `${copy.routineTomorrow} ${time}`
  }

  if (dayDelta === -1) {
    return `${copy.routineYesterday} ${time}`
  }

  return date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

export type RunOutcome = 'failed' | 'ok' | 'unknown'

/** The cron run-history rows title themselves with the outcome
 *  (`hermes_cli/web_routers/cron.py::_execution_status_title`): "COMPLETED ·
 *  …", "FAILED · reason". Anything older or unlabelled stays `unknown` so the
 *  UI never paints a green tick it did not see. */
export function runOutcome(run: Pick<SessionInfo, 'title'>): RunOutcome {
  const label = (run.title ?? '').trim().toUpperCase()

  if (/^(FAILED|MISSED|CANCELLED)\b/.test(label)) {
    return 'failed'
  }

  return /^COMPLETED\b/.test(label) ? 'ok' : 'unknown'
}

const CARD_ID = /\bt_[0-9a-f]{8}\b/gi

/** Card ids a run's own recorded output names. Order kept, duplicates dropped. */
export function cardIdsInRun(run: Pick<SessionInfo, 'preview' | 'title'>): string[] {
  const text = `${run.title ?? ''}\n${run.preview ?? ''}`
  const found = text.match(CARD_ID) ?? []

  return [...new Set(found.map(id => id.toLowerCase()))]
}

/** Active first, soonest next run at the top; paused jobs last. */
export function orderRoutines(jobs: readonly CronJob[]): CronJob[] {
  const rank = (job: CronJob) => (routineState(job) === 'paused' ? 1 : 0)

  const next = (job: CronJob) => {
    const time = Date.parse(job.next_run_at ?? '')

    return Number.isFinite(time) ? time : Number.POSITIVE_INFINITY
  }

  return [...jobs].sort((a, b) => rank(a) - rank(b) || next(a) - next(b) || jobTitle(a).localeCompare(jobTitle(b)))
}

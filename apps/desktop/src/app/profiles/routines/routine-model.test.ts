// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'

import { en } from '@/i18n/en'
import type { CronJob } from '@/types/cron'
import type { SessionInfo } from '@/types/hermes'

import {
  cardIdsInRun,
  formatRoutineWhen,
  orderRoutines,
  routineLastRunFailed,
  routineScheduleText,
  routineState,
  runOutcome
} from './routine-model'

const job = (over: Partial<CronJob> & { id: string }): CronJob =>
  ({
    deliver: 'local',
    enabled: true,
    prompt: 'work',
    schedule: { expr: '0 8 * * *', kind: 'cron' },
    state: 'scheduled',
    ...over
  }) as CronJob

describe('routineScheduleText', () => {
  it('says a weekday job in words', () => {
    const row = job({ id: 'a', schedule: { expr: '0 8,13 * * 1-5', kind: 'cron' } })

    expect(routineScheduleText(row, en.cron)).toMatch(/^Weekdays at 8:00\s?AM and 1:00\s?PM$/)
  })

  it('says an interval in words', () => {
    const row = job({ id: 'b', schedule: { expr: 'every 30m', kind: 'interval' } })

    expect(routineScheduleText(row, en.cron)).toBe('Every 30 minutes')
  })

  it('keeps the backend sentence for a form it cannot read', () => {
    const row = job({
      id: 'c',
      schedule: { expr: '0 8 1-3 * *', kind: 'cron' },
      schedule_display: 'Every day at 8:00 AM, days 1-3'
    })

    expect(routineScheduleText(row, en.cron)).toBe('Every day at 8:00 AM, days 1-3')
  })

  it('falls back to the raw expression when the backend sent no sentence', () => {
    const row = job({ id: 'd', schedule: { expr: '0 8 1-3 * *', kind: 'cron' }, schedule_display: '' })

    expect(routineScheduleText(row, en.cron)).toBe('0 8 1-3 * *')
  })
})

describe('routineState and routineLastRunFailed', () => {
  it('reads a disabled job as paused', () => {
    expect(routineState(job({ enabled: false, id: 'a', state: undefined }))).toBe('paused')
    expect(routineState(job({ id: 'a', state: 'paused' }))).toBe('paused')
    expect(routineState(job({ id: 'a' }))).toBe('active')
  })

  it('treats a backend error state, a last_error, or a failed execution as a failed last run', () => {
    expect(routineLastRunFailed(job({ id: 'a', state: 'error' }))).toBe(true)
    expect(routineLastRunFailed(job({ id: 'a', last_error: 'boom' }))).toBe(true)
    expect(
      routineLastRunFailed(job({ id: 'a', latest_execution: { status: 'failed' } as CronJob['latest_execution'] }))
    ).toBe(true)
    expect(routineLastRunFailed(job({ id: 'a' }))).toBe(false)
  })
})

describe('orderRoutines', () => {
  it('puts active routines by next run first, then paused ones', () => {
    const rows = orderRoutines([
      job({ id: 'late', next_run_at: '2026-12-04T20:00:00Z' }),
      job({ enabled: false, id: 'paused', next_run_at: '2026-12-04T01:00:00Z', state: 'paused' }),
      job({ id: 'soon', next_run_at: '2026-12-04T14:00:00Z' })
    ])

    expect(rows.map(row => row.id)).toEqual(['soon', 'late', 'paused'])
  })
})

describe('cardIdsInRun', () => {
  it('finds the card a run recorded, once, lowercased', () => {
    const run = { preview: 'intake bb8-intake created T_DEADBEEF', title: 'COMPLETED · created t_deadbeef' }

    expect(cardIdsInRun(run)).toEqual(['t_deadbeef'])
  })

  it('finds nothing when the output names no card', () => {
    expect(cardIdsInRun({ preview: 'skipped: not first weekday', title: 'SKIPPED' })).toEqual([])
  })

  it('ignores a bare t_ prefix that is not eight hex characters', () => {
    expect(cardIdsInRun({ preview: 'see t_deadbe and t_1234567', title: '' })).toEqual([])
  })
})

describe('runOutcome', () => {
  const run = (title: string) => ({ title } as Pick<SessionInfo, 'title'>)

  it('reads the backend outcome labels', () => {
    expect(runOutcome(run('COMPLETED · intake bb8-intake'))).toBe('ok')
    expect(runOutcome(run('FAILED · script exited 1'))).toBe('failed')
    expect(runOutcome(run('MISSED · scheduler down'))).toBe('failed')
  })

  it('never guesses success for an unlabelled row', () => {
    expect(runOutcome(run(''))).toBe('unknown')
    expect(runOutcome(run('intake bb8-intake'))).toBe('unknown')
  })
})

describe('formatRoutineWhen', () => {
  const now = new Date(2026, 11, 3, 12, 0, 0)

  it('names today, tomorrow and yesterday', () => {
    expect(formatRoutineWhen(new Date(2026, 11, 3, 13, 0).toISOString(), en.profiles, now)).toMatch(/^today /)
    expect(formatRoutineWhen(new Date(2026, 11, 4, 8, 0).toISOString(), en.profiles, now)).toMatch(/^tomorrow /)
    expect(formatRoutineWhen(new Date(2026, 11, 2, 16, 30).toISOString(), en.profiles, now)).toMatch(/^yesterday /)
  })

  it('reads epoch seconds and gives up on nothing', () => {
    expect(formatRoutineWhen(Math.floor(new Date(2026, 11, 3, 13, 0).getTime() / 1000), en.profiles, now)).toMatch(
      /^today /
    )
    expect(formatRoutineWhen(null, en.profiles, now)).toBeNull()
    expect(formatRoutineWhen('not a date', en.profiles, now)).toBeNull()
  })
})

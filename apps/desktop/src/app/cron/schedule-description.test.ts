import { describe, expect, it } from 'vitest'

import { en } from '@/i18n/en'

import { describeCronSchedule } from './schedule-description'

describe('describeCronSchedule', () => {
  it.each([
    ['0 8,13 * * 1-5', 'Weekdays at 8:00 AM and 1:00 PM'],
    ['30 16 * * 1-5', 'Weekdays at 4:30 PM'],
    ['every 30m', 'Every 30 minutes']
  ])('describes %s in plain words', (expression, expected) => {
    expect(describeCronSchedule(expression, en.cron)).toBe(expected)
  })

  it('does not guess a description for unsupported cron syntax', () => {
    expect(describeCronSchedule('0 8 1-3 * *', en.cron)).toBeNull()
  })
})

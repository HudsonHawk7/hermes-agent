import type { Translations } from '@/i18n'

function partsFor(expression: string): null | [string, string, string, string, string] {
  const parts = expression.trim().replace(/\s+/g, ' ').split(' ')

  return parts.length === 5 ? (parts as [string, string, string, string, string]) : null
}

function formatTime(minute: number, hour: number): string {
  return new Date(2000, 0, 1, hour, minute).toLocaleTimeString(undefined, {
    hour: 'numeric',
    minute: '2-digit'
  })
}

function joinTimes(times: string[]): string {
  if (times.length < 2) {return times[0] ?? ''}

  if (times.length === 2) {return `${times[0]} and ${times[1]}`}

  return `${times.slice(0, -1).join(', ')}, and ${times[times.length - 1]}`
}

/** Describe only the cron forms this helper can interpret without ambiguity. */
export function describeCronSchedule(expression: string, copy: Translations['cron']): null | string {
  const interval = /^every\s+(\d+)\s*m$/i.exec(expression.trim())

  if (interval) {
    const minutes = Number(interval[1])

    return minutes > 0 ? copy.everyMinutes(minutes) : null
  }

  const parts = partsFor(expression)

  if (!parts) {return null}

  const [minuteText, hourText, dayOfMonth, month, dayOfWeek] = parts
  const minute = Number(minuteText)

  if (!Number.isInteger(minute) || minute < 0 || minute > 59) {return null}

  const hourTokens = hourText.split(',')
  const hours = hourTokens.map(Number)

  if (hours.some(hour => !Number.isInteger(hour) || hour < 0 || hour > 23) || new Set(hours).size !== hours.length) {
    return null
  }

  if (!['*', '1-5'].includes(dayOfWeek) || dayOfMonth !== '*' || month !== '*') {return null}

  const times = joinTimes(hours.map(hour => formatTime(minute, hour)))

  if (dayOfWeek === '1-5') {return copy.weekdaysAt(times)}

  if (dayOfWeek === '*') {return copy.everyDayAt(times)}

  return null
}

import { jobTitle, STATE_DOT } from '@/app/cron/job-state'
import { Codicon } from '@/components/ui/codicon'
import { Switch } from '@/components/ui/switch'
import type { Translations } from '@/i18n/types'
import { cn } from '@/lib/utils'
import type { CronJob } from '@/types/hermes'

import { formatRoutineWhen, routineLastRunFailed, routineScheduleText, routineState } from './routine-model'

export interface RoutineRowProps {
  busy: boolean
  copy: Translations['profiles']
  cronCopy: Translations['cron']
  expanded: boolean
  job: CronJob
  onOpen: () => void
  onToggle: () => void
}

/** One routine: clock, name, state, plain-words schedule, last/next, switch. */
export function RoutineRow({ busy, copy, cronCopy, expanded, job, onOpen, onToggle }: RoutineRowProps) {
  const failed = routineLastRunFailed(job)
  const paused = routineState(job) === 'paused'
  const tone = failed ? 'error' : paused ? 'paused' : 'scheduled'
  const lastRun = formatRoutineWhen(job.last_run_at, copy)
  const nextRun = formatRoutineWhen(job.next_run_at, copy)
  const last = lastRun === null ? copy.routineNever : lastRun
  const next = nextRun ?? copy.routineNoNextRun

  return (
    <div
      className={cn(
        'flex items-start gap-2 rounded-md pr-2 transition-colors hover:bg-(--ui-row-active-background)/60',
        expanded && 'bg-(--ui-row-active-background)'
      )}
    >
      <button
        aria-expanded={expanded}
        className="flex min-w-0 flex-1 items-start gap-2 rounded-md px-2 py-2 text-left"
        onClick={onOpen}
        type="button"
      >
        <Codicon className="mt-0.5 shrink-0 text-muted-foreground/55" name="watch" size="0.85rem" />
        <span className="min-w-0 flex-1">
          <span className="flex min-w-0 items-center gap-1.5">
            <span className="truncate text-[0.8rem] font-medium text-foreground/90">{jobTitle(job)}</span>
            <span aria-hidden="true" className={cn('size-1.5 shrink-0 rounded-full', STATE_DOT[tone])} />
            <span
              className={cn(
                'shrink-0 text-[0.68rem]',
                failed ? 'text-destructive' : paused ? 'text-amber-500' : 'text-muted-foreground'
              )}
            >
              {paused ? copy.routinePaused : copy.routineActive}
            </span>
          </span>
          <span className="mt-0.5 block truncate text-[0.74rem] text-(--ui-text-secondary)">
            {routineScheduleText(job, cronCopy)}
          </span>
          <span
            className={cn(
              'mt-0.5 block truncate text-[0.68rem]',
              failed ? 'text-destructive' : 'text-muted-foreground/70'
            )}
          >
            {(failed ? copy.routineLastRunFailed(last) : copy.routineLastRun(last)) + ' · ' + copy.routineNextRun(next)}
          </span>
        </span>
        <Codicon
          className="mt-1 shrink-0 text-muted-foreground/45"
          name={expanded ? 'chevron-up' : 'chevron-down'}
          size="0.85rem"
        />
      </button>
      <Switch
        aria-label={jobTitle(job)}
        checked={job.enabled}
        className="mt-2"
        disabled={busy}
        onCheckedChange={onToggle}
        size="xs"
      />
    </div>
  )
}

import { jobIsScriptOnly } from '@/app/cron/cron-job-model'
import { isCronRunRow, openCronRun } from '@/app/cron/open-cron-run'
import { Codicon } from '@/components/ui/codicon'
import type { Translations } from '@/i18n/types'
import { cn } from '@/lib/utils'
import type { CronJob } from '@/types/cron'
import type { SessionInfo } from '@/types/hermes'

import { cardIdsInRun, formatRoutineWhen, routineLastRunFailed, routineScheduleText, runOutcome } from './routine-model'
import { useCardTitles, useRoutineRuns } from './use-routines'

export interface RoutineDetailProps {
  copy: Translations['profiles']
  cronCopy: Translations['cron']
  job: CronJob
  onOpenCard: (taskId: string) => void
  onOpenSession: (sessionId: string) => void
  onRunAgain: () => void
  profile: string
  running: boolean
}

function MetaRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex min-w-0 gap-3 py-0.5">
      <span className="w-20 shrink-0 text-[0.7rem] text-muted-foreground/70">{label}</span>
      <span className="min-w-0 break-words text-[0.74rem] text-foreground/85">{value}</span>
    </div>
  )
}

/** Everything about one routine, plus its run history and the cards the runs
 *  opened. */
export function RoutineDetail({
  copy,
  cronCopy,
  job,
  onOpenCard,
  onOpenSession,
  onRunAgain,
  profile,
  running
}: RoutineDetailProps) {
  const runs = useRoutineRuns(profile, job.id)
  const rows: SessionInfo[] = runs.data ?? []
  const cardIds = [...new Set(rows.flatMap(cardIdsInRun))]
  const titles = useCardTitles(cardIds)

  const failed = routineLastRunFailed(job)
  const lastRun = formatRoutineWhen(job.last_run_at, copy) ?? copy.routineNever
  const nextRun = formatRoutineWhen(job.next_run_at, copy) ?? copy.routineNoNextRun
  const expr = (job.schedule?.expr ?? '').trim()

  return (
    <div className="mt-1 space-y-2 rounded-md border border-(--ui-border) bg-(--ui-bg-secondary)/40 px-3 py-2">
      <div>
        <MetaRow label={copy.routineDetailSchedule} value={routineScheduleText(job, cronCopy)} />
        {expr === '' ? null : <MetaRow label={copy.routineDetailCron} value={expr} />}
        <MetaRow label={copy.routineDetailDeliver} value={(job.deliver ?? 'local').trim()} />
        <MetaRow label={copy.routineDetailLastRun} value={lastRun} />
        <MetaRow label={copy.routineDetailNextRun} value={nextRun} />
      </div>

      {jobIsScriptOnly(job) ? (
        <MetaRow label={copy.routineDetailScript} value={(job.script ?? '').trim()} />
      ) : (
        <div>
          <div className="text-[0.7rem] text-muted-foreground/70">{copy.routineDetailPrompt}</div>
          <div className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-(--ui-bg-primary)/60 px-2 py-1.5 text-[0.72rem] text-foreground/85">
            {(job.prompt ?? '').trim()}
          </div>
        </div>
      )}

      {failed ? (
        <div className="flex flex-wrap items-center gap-2 rounded bg-destructive/10 px-2 py-1.5">
          <span className="min-w-0 flex-1 break-words text-[0.7rem] text-destructive">
            {(job.last_error ?? '').trim() || copy.routineDetailFailedLabel}
          </span>
          <button
            className="shrink-0 rounded border border-(--ui-border) px-2 py-0.5 text-[0.7rem] text-foreground/85 hover:bg-(--ui-row-active-background) disabled:opacity-50"
            disabled={running}
            onClick={onRunAgain}
            type="button"
          >
            {copy.routineRunAgain}
          </button>
        </div>
      ) : null}

      <div>
        <div className="text-[0.7rem] text-muted-foreground/70">{cronCopy.runHistory}</div>
        {runs.isError ? (
          <div className="text-[0.7rem] text-destructive">{copy.routinesFailedLoad}</div>
        ) : rows.length === 0 ? (
          <div className="text-[0.7rem] text-muted-foreground/60">{cronCopy.noRuns}</div>
        ) : (
          <ul className="mt-1 space-y-1">
            {rows.map(run => {
              const outcome = runOutcome(run)
              const when = formatRoutineWhen(run.started_at, copy) ?? ''
              const openable = isCronRunRow(run)
              const runCards = cardIdsInRun(run)

              return (
                <li className="rounded px-1 py-0.5 hover:bg-(--ui-row-active-background)/60" key={run.id}>
                  <button
                    className={cn(
                      'flex w-full min-w-0 items-baseline gap-2 text-left text-[0.7rem]',
                      openable ? 'cursor-pointer' : 'cursor-default'
                    )}
                    disabled={!openable}
                    onClick={() => openCronRun(run, sessionId => onOpenSession(sessionId))}
                    type="button"
                  >
                    <span className="shrink-0 tabular-nums text-muted-foreground/70">{when}</span>
                    <span
                      className={cn(
                        'min-w-0 flex-1 truncate',
                        outcome === 'failed' ? 'text-destructive' : 'text-foreground/80'
                      )}
                    >
                      {outcome === 'failed' ? <Codicon className="mr-1" name="error" size="0.75rem" /> : null}
                      {(run.title ?? '').trim() || (run.preview ?? '').trim()}
                    </span>
                  </button>
                  {runCards.length === 0 ? null : (
                    <div className="mt-0.5 flex flex-wrap gap-1 pl-1">
                      {runCards.map(id => {
                        const title = titles.data?.[id]

                        return title ? (
                          <button
                            aria-label={copy.routineOpenCard(title)}
                            className="rounded-full border border-(--ui-border) px-2 py-px text-[0.66rem] text-foreground/80 hover:bg-(--ui-row-active-background)"
                            key={id}
                            onClick={() => onOpenCard(id)}
                            type="button"
                          >
                            {id} · {title}
                          </button>
                        ) : (
                          <span
                            className="rounded-full border border-(--ui-border) px-2 py-px text-[0.66rem] text-muted-foreground/60"
                            key={id}
                          >
                            {id} · {copy.routineCardNotFound}
                          </span>
                        )
                      })}
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </div>
  )
}

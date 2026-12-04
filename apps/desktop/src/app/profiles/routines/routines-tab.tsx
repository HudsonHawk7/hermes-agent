import { useState } from 'react'

import { CronEditorDialog, DEFAULT_DELIVER, type EditorValues } from '@/app/cron/index'
import { Codicon } from '@/components/ui/codicon'
import { type AutomationBlueprint, createCronJob, instantiateAutomationBlueprint } from '@/hermes'
import type { Translations } from '@/i18n/types'

import { RoutineDetail } from './routine-detail'
import { orderRoutines } from './routine-model'
import { RoutineRow } from './routine-row'
import { useRoutineJobs, useRoutineToggle, useRoutineTrigger } from './use-routines'

/** Four rows fit above the fold; the rest wait behind "Show more" so a bot with
 *  25 routines does not turn the panel into a scroll of doom. */
const VISIBLE_ROUTINES = 4

export interface RoutinesTabProps {
  copy: Translations['profiles']
  cronCopy: Translations['cron']
  onOpenCard: (taskId: string) => void
  onOpenSession: (sessionId: string) => void
  profile: string
}

/** The bot's own scheduled work, read live from the cron store for THAT profile. */
export function RoutinesTab({ copy, cronCopy, onOpenCard, onOpenSession, profile }: RoutinesTabProps) {
  const jobs = useRoutineJobs(profile)
  const { pending, toggle } = useRoutineToggle(profile, copy.routineToggleFailed)
  const { run, running } = useRoutineTrigger(profile, copy.routineRunFailed, copy.routineRunQueued)
  const [expandedId, setExpandedId] = useState<null | string>(null)
  const [showAll, setShowAll] = useState(false)
  const [editorOpen, setEditorOpen] = useState(false)

  const ordered = orderRoutines(jobs.data ?? [])
  const visible = showAll ? ordered : ordered.slice(0, VISIBLE_ROUTINES)
  const hidden = ordered.length - visible.length

  async function handleCreate(values: EditorValues) {
    await createCronJob(
      {
        prompt: values.prompt,
        schedule: values.schedule,
        name: values.name || undefined,
        deliver: values.deliver || DEFAULT_DELIVER,
        ...(typeof values.catchUp === 'boolean' ? { catch_up: values.catchUp } : {}),
        ...(values.model.trim() ? { model: values.model.trim(), provider: values.provider.trim() || undefined } : {})
      },
      { profile }
    )

    setEditorOpen(false)
    await jobs.refetch()
  }

  async function handleBlueprintCreate(blueprint: AutomationBlueprint, values: Record<string, string>) {
    await instantiateAutomationBlueprint({ blueprint: blueprint.key, values }, profile)
    setEditorOpen(false)
    await jobs.refetch()
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-slot="routines-tab">
      <div className="flex items-center justify-between pb-1">
        <span className="text-[0.66rem] font-medium tracking-wide text-muted-foreground/60 uppercase">
          {copy.routinesHeading}
        </span>
      </div>

      <div className="min-h-0 flex-1 overflow-auto">
        {jobs.isPending ? (
          <div className="px-2 py-3 text-[0.74rem] text-muted-foreground/70">{copy.routinesLoading}</div>
        ) : jobs.isError ? (
          <div className="flex items-center gap-2 rounded bg-destructive/10 px-2 py-2 text-[0.74rem] text-destructive">
            <span className="min-w-0 flex-1">{copy.routinesFailedLoad}</span>
            <button
              className="shrink-0 rounded border border-(--ui-border) px-2 py-0.5 text-[0.7rem] text-foreground/85 hover:bg-(--ui-row-active-background)"
              onClick={() => void jobs.refetch()}
              type="button"
            >
              {copy.routinesRetry}
            </button>
          </div>
        ) : ordered.length === 0 ? (
          <div className="flex flex-col items-start gap-2 px-2 py-4" data-slot="routines-empty">
            <Codicon className="text-muted-foreground/45" name="watch" size="1rem" />
            <div className="text-[0.8rem] font-medium text-foreground/85">{copy.routinesEmptyTitle}</div>
            <div className="text-[0.72rem] text-muted-foreground/70">{copy.routinesEmptyDesc}</div>
            <button
              className="mt-1 flex items-center gap-1 rounded border border-(--ui-border) px-2 py-1 text-[0.72rem] text-foreground/85 hover:bg-(--ui-row-active-background)"
              onClick={() => setEditorOpen(true)}
              type="button"
            >
              <Codicon name="add" size="0.8rem" />
              {copy.routinesAdd}
            </button>
          </div>
        ) : (
          <div className="space-y-0.5">
            {visible.map(job => {
              const expanded = expandedId === job.id

              return (
                <div data-slot="routine" key={job.id}>
                  <RoutineRow
                    busy={pending.has(job.id)}
                    copy={copy}
                    cronCopy={cronCopy}
                    expanded={expanded}
                    job={job}
                    onOpen={() => setExpandedId(current => (current === job.id ? null : job.id))}
                    onToggle={() => void toggle(job)}
                  />
                  {expanded ? (
                    <RoutineDetail
                      copy={copy}
                      cronCopy={cronCopy}
                      job={job}
                      onOpenCard={onOpenCard}
                      onOpenSession={onOpenSession}
                      onRunAgain={() => void run(job)}
                      profile={profile}
                      running={running.has(job.id)}
                    />
                  ) : null}
                </div>
              )
            })}
          </div>
        )}
      </div>

      {ordered.length === 0 ? null : (
        <div className="flex items-center gap-2 pt-1">
          {hidden > 0 ? (
            <button
              className="rounded px-1.5 py-0.5 text-[0.7rem] text-muted-foreground/80 hover:bg-(--ui-row-active-background)"
              onClick={() => setShowAll(true)}
              type="button"
            >
              {copy.routinesShowMore(hidden)}
            </button>
          ) : showAll && ordered.length > VISIBLE_ROUTINES ? (
            <button
              className="rounded px-1.5 py-0.5 text-[0.7rem] text-muted-foreground/80 hover:bg-(--ui-row-active-background)"
              onClick={() => setShowAll(false)}
              type="button"
            >
              {copy.routinesShowLess}
            </button>
          ) : null}
          <button
            className="ml-auto flex items-center gap-1 rounded px-1.5 py-0.5 text-[0.7rem] text-foreground/80 hover:bg-(--ui-row-active-background)"
            onClick={() => setEditorOpen(true)}
            type="button"
          >
            <Codicon name="add" size="0.8rem" />
            {copy.routinesAdd}
          </button>
        </div>
      )}

      {editorOpen ? (
        <CronEditorDialog
          blueprintProfile={profile}
          editor={{ mode: 'create' }}
          onBlueprintCreate={handleBlueprintCreate}
          onClose={() => setEditorOpen(false)}
          onSave={handleCreate}
        />
      ) : null}
    </div>
  )
}

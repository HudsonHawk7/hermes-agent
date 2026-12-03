import { type ReactElement, useCallback, useEffect, useState } from 'react'

import { Button } from '@/components/ui/button'
import { useI18n } from '@/i18n'
import { Loader2, RefreshCw } from '@/lib/icons'
import { confirm } from '@/store/confirm'

import type { JumpLastResult, JumpResult, JumpStatus } from '../../../electron/hyperdrive-jump-types'

import { deriveJumpPanel, newestHistoryEntry } from './hyperdrive-jump-state'
import { SectionHeading } from './primitives'

const POLL_MS = 2000
// Desktop was told to close for a switch; if it is still here this long after ACCEPTED, stop saying it is closing.
const CLOSE_STALL_MS = 30_000

type PrepareState = Extract<JumpResult, { kind: 'status' }>['prepare']

type Load =
  | { kind: 'error'; message: string }
  | { kind: 'loading' }
  | { kind: 'no-slots' }
  | { kind: 'ready'; prepare: PrepareState; status: JumpStatus }

const label = (sha: null | string, subject: null | string): string =>
  [sha?.slice(0, 9), subject].filter(Boolean).join('  ')

/** About ▸ Hermes updates: the running version, the spare copy, and the three buttons. */
export function HyperdriveJumpPanel(): ReactElement {
  const { t } = useI18n()
  const c = t.settings.about.jump
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [notice, setNotice] = useState<null | string>(null)
  const [closing, setClosing] = useState(false)
  const [starting, setStarting] = useState(false)
  // A switch refusal/failure main kept while this panel was closed (or that just happened).
  const [kept, setKept] = useState<JumpLastResult | null>(null)

  const refresh = useCallback(async (fetch = false): Promise<void> => {
    const jump = window.hermesDesktop?.jump

    if (!jump) {
      setLoad({ kind: 'no-slots' })

      return
    }

    const result = await jump(fetch ? { action: 'status', fetch: true } : { action: 'status' }).catch(
      (error: unknown): JumpResult => ({ kind: 'error', message: error instanceof Error ? error.message : String(error) })
    )

    if (result.kind === 'status') {
      setLoad({ kind: 'ready', prepare: result.prepare, status: result.status })

      if (result.last) {
        setKept(result.last)
      }
    } else if (result.kind === 'no-slots') {
      setLoad({ kind: 'no-slots' })
    } else if (result.kind === 'refused') {
      setLoad({ kind: 'error', message: result.reason })
    } else if (result.kind === 'error') {
      setLoad({ kind: 'error', message: result.message })
    }
  }, [])

  // Opening the panel is the one moment worth a network fetch for "N changes behind"; polls stay local.
  useEffect(() => {
    void refresh(true)
  }, [refresh])

  useEffect(() => {
    if (!closing) {
      return
    }

    const timer = setTimeout(() => {
      setClosing(false)
      setNotice(c.closeStalled)
    }, CLOSE_STALL_MS)

    return () => clearTimeout(timer)
  }, [closing, c.closeStalled])

  const busy = load.kind === 'ready' && (load.status.busy || load.prepare.running)

  useEffect(() => {
    if (!busy) {
      return
    }

    const timer = setInterval(() => void refresh(), POLL_MS)

    return () => clearInterval(timer)
  }, [busy, refresh])

  const run = async (request: Parameters<NonNullable<Window['hermesDesktop']['jump']>>[0]): Promise<void> => {
    const jump = window.hermesDesktop?.jump

    if (!jump) {
      return
    }

    setNotice(null)
    setKept(null)
    setStarting(true)

    const result = await jump(request).catch(
      (error: unknown): JumpResult => ({ kind: 'error', message: error instanceof Error ? error.message : String(error) })
    )

    setStarting(false)

    if (result.kind === 'refused') {
      setNotice(c.refused(result.reason))
    } else if (result.kind === 'error') {
      setNotice(`${c.failed}: ${result.message}`)
    } else if (result.kind === 'switching') {
      setClosing(true)
    }

    await refresh()
  }

  const switchTo = async (action: 'back' | 'switch', subject: string): Promise<void> => {
    const back = action === 'back'

    const ok = await confirm({
      title: back ? c.confirmBackTitle : c.confirmSwitchTitle,
      description: back ? c.confirmBack(subject) : c.confirmSwitch(subject),
      confirmLabel: back ? c.confirmBackAction : c.confirmSwitchAction
    })

    if (ok) {
      await run({ action })
    }
  }

  return (
    <>
      <SectionHeading icon={RefreshCw} title={c.title} />
      <div className="grid gap-3" data-testid="hyperdrive-jump-panel">
        {load.kind === 'loading' && <p className="text-sm text-muted-foreground">{c.loading}</p>}
        {load.kind === 'no-slots' && <p className="text-sm text-muted-foreground">{c.notOnJump}</p>}
        {load.kind === 'error' && (
          <p className="text-sm text-destructive" role="alert">
            {c.unreadable} {load.message}
          </p>
        )}
        {load.kind === 'ready' && (
          <ReadyPanel
            busyAction={starting || closing}
            closing={closing}
            notice={notice ?? (kept ? (kept.kind === 'refused' ? c.refused(kept.message) : `${c.failed}: ${kept.message}`) : null) ?? (load.prepare.failure ? `${c.failed}: ${load.prepare.failure}` : null)}
            onGoBack={subject => void switchTo('back', subject)}
            onPrepare={() => void run({ action: 'prepare' })}
            onSwitch={subject => void switchTo('switch', subject)}
            status={load.status}
          />
        )}
      </div>
    </>
  )
}

function ReadyPanel({
  busyAction,
  closing,
  notice,
  onGoBack,
  onPrepare,
  onSwitch,
  status
}: {
  busyAction: boolean
  closing: boolean
  notice: null | string
  onGoBack: (subject: string) => void
  onPrepare: () => void
  onSwitch: (subject: string) => void
  status: JumpStatus
}): ReactElement {
  const { t } = useI18n()
  const c = t.settings.about.jump
  const view = deriveJumpPanel(status)
  const spareLine = label(view.spare.sha, view.spare.subject)
  const upstream = status.upstream

  const spareText = {
    building: c.spareBuilding,
    'checks-failed': c.spareChecksFailed,
    empty: c.spareEmpty,
    'not-ready': c.spareNotReady,
    previous: `${c.sparePrevious}${spareLine ? `: ${spareLine}` : ''}`,
    ready: `${c.spareReady}: ${spareLine}`
  }[view.spareState]

  const spareName = view.spare.subject ?? view.spare.sha ?? ''
  const newest = newestHistoryEntry(status)
  const runningName = view.active.subject ?? view.active.sha ?? newest?.to ?? ''

  // A failed prepare, or a switch the gateway's own guard refused, leaves last_failure with no new history entry;
  // a rolled_back / rollback_failed outcome already carries it in its own text.
  const unfinished = !newest || newest.outcome === 'ok' ? status.last_failure : null

  const outcome = newest
    ? newest.outcome === 'ok'
      ? { loud: false, text: c.outcomeOk(runningName) }
      : newest.outcome === 'rolled_back'
        ? { loud: true, text: [c.outcomeRolledBack(runningName), status.last_failure].filter(Boolean).join(': ') }
        : { loud: true, text: [c.outcomeRollbackFailed, status.last_failure].filter(Boolean).join(' ') }
    : null

  const idle = !busyAction

  return (
    <>
      <dl className="grid gap-1 text-sm">
        <div className="flex gap-2">
          <dt className="text-muted-foreground">{c.running}</dt>
          <dd data-testid="jump-running">{label(view.active.sha, view.active.subject) || '-'}</dd>
        </div>
        <div className="flex gap-2">
          <dt className="text-muted-foreground">{c.spareCopy}</dt>
          <dd data-testid="jump-spare">{spareText}</dd>
        </div>
      </dl>

      {(status.busy || (busyAction && !closing)) && (
        <p className="flex items-center gap-2 text-sm" data-testid="jump-step" role="status">
          <Loader2 className="size-3.5 animate-spin" />
          {status.busy ? (status.step ?? c.spareBuilding) : c.starting}
        </p>
      )}
      {!status.busy && upstream && (
        <p className="text-sm text-muted-foreground">
          {upstream.behind_count > 0 ? `${c.behind(upstream.behind_count)} ${upstream.subject}` : c.upToDate}
        </p>
      )}
      {outcome && (
        <p
          className={outcome.loud ? 'text-sm text-destructive' : 'text-sm text-muted-foreground'}
          data-testid="jump-outcome"
          role={outcome.loud ? 'alert' : undefined}
        >
          {outcome.text}
        </p>
      )}
      {unfinished && (
        <p className="text-sm text-destructive" data-testid="jump-last-failure" role="alert">
          {c.lastFailure(unfinished)}
        </p>
      )}
      {status.restart_pending && <p className="text-sm text-muted-foreground">{c.restartPending}</p>}
      {closing && (
        <p className="text-sm" role="status">
          {c.closing}
        </p>
      )}
      {notice && (
        <p className="text-sm text-destructive" role="alert">
          {notice}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={!view.canPrepare || !idle} onClick={onPrepare} size="sm" variant="outline">
          {c.getReady}
        </Button>
        <Button
          disabled={!view.canSwitch || !idle}
          onClick={() => onSwitch(spareName)}
          size="sm"
        >
          {c.switchNow}
        </Button>
        <Button
          disabled={!view.canGoBack || !idle}
          onClick={() => onGoBack(spareName)}
          size="sm"
          variant="outline"
        >
          {c.goBack}
        </Button>
      </div>
    </>
  )
}

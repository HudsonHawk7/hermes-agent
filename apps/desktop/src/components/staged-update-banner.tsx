import { useEffect, useRef, useState } from 'react'

export interface StagedUpdateStatus {
  ready: boolean
  updated: boolean
  sessionId: string | null
  profile: string | null
  stagedCommit: string | null
  error?: string
}

export const STAGED_UPDATE_READY = "Update ready: restart when you're ready"
export const STAGED_UPDATE_RESTART = 'Restart now'
export const STAGED_UPDATE_DONE = 'Updated'

const EMPTY: StagedUpdateStatus = {
  ready: false,
  updated: false,
  sessionId: null,
  profile: null,
  stagedCommit: null
}

export function StagedUpdateBanner({
  status,
  busy,
  error,
  onRestart,
  onDismissUpdated
}: {
  status: StagedUpdateStatus
  busy?: boolean
  error?: string | null
  onRestart: () => void
  onDismissUpdated?: () => void
}) {
  if (!status.ready && !status.updated) return null
  return (
    <div
      className="pointer-events-none fixed inset-x-0 top-8 z-40 flex justify-center px-3"
      data-testid="staged-update-banner"
    >
      <div
        className="pointer-events-auto flex items-center gap-3 rounded-md border border-border bg-background/95 px-3 py-1 text-sm shadow-sm"
        role="status"
      >
        <span>{status.ready ? STAGED_UPDATE_READY : STAGED_UPDATE_DONE}</span>
        {status.ready ? (
          <button disabled={busy} onClick={onRestart} type="button">
            {busy ? 'Saving drafts…' : STAGED_UPDATE_RESTART}
          </button>
        ) : (
          <button className="underline" onClick={onDismissUpdated} type="button">Dismiss</button>
        )}
        {error ? <span>{error}</span> : null}
      </div>
    </div>
  )
}

/**
 * Polls for a staged build. A ready status never restarts the app.
 * Restart now flushes drafts first, then asks the host to swap and relaunch.
 */
export function StagedUpdateBannerHost({
  readStatus,
  restart,
  ack,
  flush,
  profile = null,
  sessionId = null,
  resumeSession,
  pollMs = 15_000
}: {
  readStatus: () => Promise<StagedUpdateStatus>
  restart: (payload: { profile: string | null; sessionId: string | null }) => Promise<{ ok: boolean; error?: string }>
  ack: () => Promise<{ ok: boolean }>
  flush: () => void
  profile?: string | null
  sessionId?: string | null
  resumeSession?: (sessionId: string) => void
  pollMs?: number
}) {
  const [status, setStatus] = useState<StagedUpdateStatus>(EMPTY)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const resumed = useRef(false)

  useEffect(() => {
    let cancelled = false
    const tick = () => {
      void readStatus().then(next => {
        if (cancelled) return
        setStatus(next)
        if (next.updated && next.sessionId && !resumed.current) {
          resumed.current = true
          resumeSession?.(next.sessionId)
        }
      }).catch(() => undefined)
    }
    tick()
    const id = window.setInterval(tick, pollMs)
    return () => {
      cancelled = true
      window.clearInterval(id)
    }
  }, [ack, pollMs, readStatus, resumeSession])

  if (!status.ready && !status.updated) return null

  return (
    <StagedUpdateBanner
      busy={busy}
      error={error}
      onDismissUpdated={() => {
        void ack()
        setStatus(EMPTY)
      }}
      onRestart={() => {
        if (busy) return
        setBusy(true)
        setError(null)
        flush()
        void restart({ profile, sessionId }).then(result => {
          if (!result.ok) {
            setBusy(false)
            setError(result.error ?? 'Restart did not start')
          }
        }).catch(err => {
          setBusy(false)
          setError(err instanceof Error ? err.message : String(err))
        })
      }}
      status={status}
    />
  )
}

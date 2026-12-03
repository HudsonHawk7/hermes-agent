import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { en } from '@/i18n/en'
import { $confirmRequest, settleConfirm } from '@/store/confirm'

import type { JumpRequest, JumpResult, JumpStatus } from '../../../electron/hyperdrive-jump-types'

import { HyperdriveJumpPanel } from './hyperdrive-jump-panel'
import { deriveJumpPanel } from './hyperdrive-jump-state'

const c = en.settings.about.jump

const slot = (sha: null | string, subject: null | string, prepared = true, checks_ok = true, last_ran_sha: null | string = null) => ({
  checks_ok,
  last_ran_sha,
  prepared,
  prepared_at: prepared ? '2026-12-02T09:00:00Z' : null,
  sha,
  subject
})

function status(over: Partial<JumpStatus> = {}): JumpStatus {
  return {
    active: 'A',
    busy: false,
    history: [],
    last_failure: null,
    restart_pending: false,
    schema: 1,
    slots: { A: slot('aaa1111222', 'running subject', true, true, 'aaa1111222'), B: slot(null, null, false, false) },
    step: null,
    upstream: { behind_count: 2, sha: 'ccc3333444', subject: 'newer subject' },
    ...over
  }
}

const ready = status({
  slots: { A: slot('aaa1111222', 'running subject', true, true, 'aaa1111222'), B: slot('ccc3333444', 'newer subject') }
})

const entry = (over: Partial<JumpStatus['history'][number]> = {}): JumpStatus['history'][number] => ({
  at: '2026-12-02T10:00:00Z',
  by: 'desktop',
  from: 'bbb2222333',
  kind: 'switch',
  outcome: 'ok',
  to: 'aaa1111222',
  ...over
})

const wentBack = status({
  active: 'A',
  history: [entry()],
  slots: {
    A: slot('aaa1111222', 'running subject', true, true, 'aaa1111222'),
    B: slot('bbb2222333', 'previous subject', true, true, 'bbb2222333')
  },
  upstream: { behind_count: 0, sha: 'aaa1111222', subject: 'running subject' }
})

const IDLE = { failure: null, running: false }

const ok = (s: JumpStatus, last: Extract<JumpResult, { kind: 'status' }>['last'] = null): JumpResult => ({
  kind: 'status',
  last,
  prepare: IDLE,
  status: s
})

type Jump = (request: JumpRequest) => Promise<JumpResult>

function install(jump: Jump | undefined): void {
  ;(window as unknown as { hermesDesktop: { jump?: Jump } }).hermesDesktop = { jump }
}

const button = (name: string): HTMLButtonElement => screen.getByRole('button', { name }) as HTMLButtonElement

describe('deriveJumpPanel', () => {
  it('enables Get update ready only when idle with something behind', () => {
    expect(deriveJumpPanel(status()).canPrepare).toBe(true)
    expect(deriveJumpPanel(status({ busy: true })).canPrepare).toBe(false)
    expect(deriveJumpPanel(status({ upstream: { behind_count: 0, sha: 'aaa1111222', subject: 's' } })).canPrepare).toBe(
      false
    )
    expect(deriveJumpPanel(status({ upstream: null })).canPrepare).toBe(true)
    expect(deriveJumpPanel(ready).canPrepare).toBe(false)
  })

  it('enables Switch now only for a prepared spare whose checks passed', () => {
    expect(deriveJumpPanel(ready).canSwitch).toBe(true)
    expect(deriveJumpPanel(status()).canSwitch).toBe(false)

    const unchecked = status({ slots: { A: slot('aaa1111222', 'r'), B: slot('ccc3333444', 'n', true, false) } })

    expect(deriveJumpPanel(unchecked).canSwitch).toBe(false)
    expect(deriveJumpPanel(unchecked).spareState).toBe('checks-failed')
    expect(deriveJumpPanel({ ...ready, busy: true }).canSwitch).toBe(false)
  })

  it('enables Go back only when the spare holds the version last run, and then not Switch now', () => {
    const back = deriveJumpPanel(wentBack)

    expect(back.canGoBack).toBe(true)
    expect(back.canSwitch).toBe(false)
    expect(back.spareState).toBe('previous')
    expect(deriveJumpPanel(ready).canGoBack).toBe(false)

    const reprepared = {
      ...wentBack,
      slots: { ...wentBack.slots, B: slot('ddd4444555', 'rebuilt', true, true, 'bbb2222333') }
    }

    expect(deriveJumpPanel(reprepared).canGoBack).toBe(false)
  })

  it('never offers Go back for a spare that cannot run, whatever it last ran', () => {
    const notPrepared = {
      ...wentBack,
      slots: { ...wentBack.slots, B: slot('bbb2222333', 'previous subject', false, false, 'bbb2222333') }
    }

    const unchecked = {
      ...wentBack,
      slots: { ...wentBack.slots, B: slot('bbb2222333', 'previous subject', true, false, 'bbb2222333') }
    }

    expect(deriveJumpPanel(notPrepared).canGoBack).toBe(false)
    expect(deriveJumpPanel(notPrepared).spareState).toBe('not-ready')
    expect(deriveJumpPanel(unchecked).canGoBack).toBe(false)
    expect(deriveJumpPanel(unchecked).spareState).toBe('checks-failed')
  })

  it('always leaves Get update ready enabled to repair a spare that cannot run', () => {
    const upToDate = { behind_count: 0, sha: 'aaa1111222', subject: 'running subject' }

    const notPrepared = {
      ...wentBack,
      slots: { ...wentBack.slots, B: slot('bbb2222333', 'previous subject', false, false, 'bbb2222333') },
      upstream: upToDate
    }

    const unchecked = {
      ...wentBack,
      slots: { ...wentBack.slots, B: slot('bbb2222333', 'previous subject', true, false, 'bbb2222333') },
      upstream: upToDate
    }

    expect(deriveJumpPanel(notPrepared).canPrepare).toBe(true)
    expect(deriveJumpPanel(unchecked).canPrepare).toBe(true)
  })

  it('decides Go back from the spare slot last_ran_sha, never from history', () => {
    const noHistory = { ...wentBack, history: [] }
    const wrongHistory = { ...ready, history: [entry({ from: 'ccc3333444', to: 'aaa1111222' })] }

    expect(deriveJumpPanel(noHistory).canGoBack).toBe(true)
    expect(deriveJumpPanel(wrongHistory).canGoBack).toBe(false)
    expect(deriveJumpPanel({ ...wentBack, busy: true }).canGoBack).toBe(false)
  })
})

describe('HyperdriveJumpPanel', () => {
  beforeEach(() => {
    settleConfirm(false)
  })

  afterEach(() => {
    cleanup()
    vi.useRealTimers()
    delete (window as unknown as { hermesDesktop?: unknown }).hermesDesktop
  })

  it('on an install without slots says so, and shows no buttons', async () => {
    const jump = vi.fn<Jump>().mockResolvedValue({ kind: 'no-slots' })

    install(jump)
    render(<HyperdriveJumpPanel />)

    expect(await screen.findByText(c.notOnJump)).toBeTruthy()
    expect(screen.queryAllByRole('button')).toHaveLength(0)
    expect(jump).toHaveBeenCalledTimes(1)
  })

  it('on an older shell with no door says the same and shows no buttons', async () => {
    install(undefined)
    render(<HyperdriveJumpPanel />)

    expect(await screen.findByText(c.notOnJump)).toBeTruthy()
    expect(screen.queryAllByRole('button')).toHaveLength(0)
  })

  it('shows the running version, an empty spare, and only Get update ready enabled', async () => {
    install(vi.fn<Jump>().mockResolvedValue(ok(status())))
    render(<HyperdriveJumpPanel />)

    expect((await screen.findByTestId('jump-running')).textContent).toContain('running subject')
    expect(screen.getByTestId('jump-spare').textContent).toBe(c.spareEmpty)
    expect(button(c.getReady).disabled).toBe(false)
    expect(button(c.switchNow).disabled).toBe(true)
    expect(button(c.goBack).disabled).toBe(true)
  })

  it('shows a ready spare and enables only Switch now, behind a confirm naming the subject', async () => {
    const jump = vi.fn<Jump>().mockImplementation(async request =>
      request.action === 'status' ? ok(ready) : { kind: 'switching' }
    )

    install(jump)
    render(<HyperdriveJumpPanel />)

    await screen.findByTestId('jump-running')
    expect(screen.getByTestId('jump-spare').textContent).toContain('newer subject')
    expect(button(c.switchNow).disabled).toBe(false)
    expect(button(c.goBack).disabled).toBe(true)
    expect(button(c.getReady).disabled).toBe(true)

    fireEvent.click(button(c.switchNow))

    await waitFor(() => expect($confirmRequest.get()).not.toBeNull())
    expect($confirmRequest.get()?.description).toBe(
      'Desktop will close and reopen on newer subject. Running cards finish first.'
    )
    expect(jump.mock.calls.some(([r]) => r.action === 'switch')).toBe(false)

    settleConfirm(true)

    await waitFor(() => expect(jump).toHaveBeenCalledWith({ action: 'switch' }))
    expect(await screen.findByText(c.closing)).toBeTruthy()
  })

  it('a declined confirm sends nothing', async () => {
    const jump = vi.fn<Jump>().mockResolvedValue(ok(ready))

    install(jump)
    render(<HyperdriveJumpPanel />)
    await screen.findByTestId('jump-running')

    fireEvent.click(button(c.switchNow))
    await waitFor(() => expect($confirmRequest.get()).not.toBeNull())
    settleConfirm(false)

    await act(async () => {
      await Promise.resolve()
    })
    expect(jump.mock.calls.every(([r]) => r.action === 'status')).toBe(true)
  })

  it('enables only Go back after a switch, and sends back after the confirm', async () => {
    const jump = vi.fn<Jump>().mockImplementation(async request =>
      request.action === 'status' ? ok(wentBack) : { kind: 'switching' }
    )

    install(jump)
    render(<HyperdriveJumpPanel />)
    await screen.findByTestId('jump-running')

    expect(button(c.goBack).disabled).toBe(false)
    expect(button(c.switchNow).disabled).toBe(true)
    expect(screen.getByTestId('jump-spare').textContent).toContain(c.sparePrevious)

    fireEvent.click(button(c.goBack))
    await waitFor(() => expect($confirmRequest.get()).not.toBeNull())
    settleConfirm(true)
    await waitFor(() => expect(jump).toHaveBeenCalledWith({ action: 'back' }))
  })

  it('greys out Go back and offers Get update ready when the spare can no longer run', async () => {
    const stale = status({
      active: 'A',
      slots: {
        A: slot('aaa1111222', 'running subject', true, true, 'aaa1111222'),
        B: slot('bbb2222333', 'previous subject', false, false, 'bbb2222333')
      },
      upstream: { behind_count: 0, sha: 'aaa1111222', subject: 'running subject' }
    })

    install(vi.fn<Jump>().mockResolvedValue(ok(stale)))
    render(<HyperdriveJumpPanel />)

    await screen.findByTestId('jump-running')
    expect(screen.getByTestId('jump-spare').textContent).toBe(c.spareNotReady)
    expect(button(c.goBack).disabled).toBe(true)
    expect(button(c.getReady).disabled).toBe(false)
    expect(button(c.switchNow).disabled).toBe(true)
  })

  it('Get update ready starts prepare, then polls every 2 seconds while busy and stops when done', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })

    const phases: JumpStatus[] = [
      status(),
      status({ busy: true, step: 'Building Desktop' }),
      status({ busy: true, step: 'Running checks' }),
      ready
    ]

    let reads = 0

    const jump = vi.fn<Jump>().mockImplementation(async request => {
      if (request.action === 'prepare') {
        return { kind: 'started' }
      }

      return ok(phases[Math.min(reads++, phases.length - 1)])
    })

    install(jump)
    render(<HyperdriveJumpPanel />)
    await screen.findByTestId('jump-running')

    fireEvent.click(button(c.getReady))
    await waitFor(() => expect(jump).toHaveBeenCalledWith({ action: 'prepare' }))

    expect((await screen.findByTestId('jump-step')).textContent).toContain('Building Desktop')
    expect(button(c.getReady).disabled).toBe(true)
    expect(button(c.switchNow).disabled).toBe(true)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect((await screen.findByTestId('jump-step')).textContent).toContain('Running checks')

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    await waitFor(() => expect(button(c.switchNow).disabled).toBe(false))

    const settled = jump.mock.calls.length

    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000)
    })
    expect(jump.mock.calls.length).toBe(settled)
  })

  it('shows a refusal reason verbatim', async () => {
    const jump = vi.fn<Jump>().mockImplementation(async request =>
      request.action === 'status'
        ? ok(status())
        : { kind: 'refused', reason: 'another update is running' }
    )

    install(jump)
    render(<HyperdriveJumpPanel />)
    await screen.findByTestId('jump-running')

    fireEvent.click(button(c.getReady))

    expect((await screen.findByRole('alert')).textContent).toBe(c.refused('another update is running'))
  })

  it('keeps polling while the helper this window started is alive, and shows how it failed', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })

    const phases = [
      { failure: null, running: true },
      { failure: 'another update is running', running: false }
    ]

    let reads = 0

    const jump = vi.fn<Jump>().mockImplementation(
      async (): Promise<JumpResult> => ({
        kind: 'status',
        last: null,
        prepare: phases[Math.min(reads++, phases.length - 1)],
        status: status()
      })
    )

    install(jump)
    render(<HyperdriveJumpPanel />)
    await screen.findByTestId('jump-running')

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })

    expect((await screen.findByRole('alert')).textContent).toBe(`${c.failed}: another update is running`)
  })

  it('shows Starting while a switch waits for the helper to accept, with every button off', async () => {
    let release: (value: JumpResult) => void = () => undefined

    const jump = vi.fn<Jump>().mockImplementation(request =>
      request.action === 'status'
        ? Promise.resolve(ok(ready))
        : new Promise<JumpResult>(resolve => {
            release = resolve
          })
    )

    install(jump)
    render(<HyperdriveJumpPanel />)
    await screen.findByTestId('jump-running')

    fireEvent.click(button(c.switchNow))
    await waitFor(() => expect($confirmRequest.get()).not.toBeNull())
    settleConfirm(true)

    expect((await screen.findByTestId('jump-step')).textContent).toContain(c.starting)
    expect(button(c.switchNow).disabled).toBe(true)

    release({ kind: 'refused', reason: 'cards are running' })
    expect((await screen.findByRole('alert')).textContent).toBe(c.refused('cards are running'))
  })

  it('asks the CLI to refresh upstream once on open, and the polls after it do not', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })

    const phases = [status({ busy: true, step: 'Building Desktop' }), status({ busy: true }), ready]
    let reads = 0

    const jump = vi.fn<Jump>().mockImplementation(async () => ok(phases[Math.min(reads++, phases.length - 1)]))

    install(jump)
    render(<HyperdriveJumpPanel />)
    await screen.findByTestId('jump-running')

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })

    const statusCalls = jump.mock.calls.map(([r]) => r).filter(r => r.action === 'status')

    expect(statusCalls.length).toBeGreaterThanOrEqual(2)
    expect(statusCalls[0]).toEqual({ action: 'status', fetch: true })
    expect(statusCalls.slice(1).every(r => !('fetch' in r))).toBe(true)
  })

  describe('the newest history entry outcome', () => {
    const withHistory = (history: JumpStatus['history'], over: Partial<JumpStatus> = {}) =>
      status({ history, ...over })

    it('says Switched to <subject> after an ok switch, picking the newest entry by time', async () => {
      const older = entry({ at: '2026-12-01T10:00:00Z', outcome: 'rolled_back' })
      const newest = entry({ at: '2026-12-02T10:00:00Z', outcome: 'ok' })

      install(vi.fn<Jump>().mockResolvedValue(ok(withHistory([newest, older]))))
      render(<HyperdriveJumpPanel />)

      expect((await screen.findByTestId('jump-outcome')).textContent).toBe(c.outcomeOk('running subject'))
    })

    it('says Switch failed, back on <subject> after a rolled_back switch, with the failure text', async () => {
      install(
        vi
          .fn<Jump>()
          .mockResolvedValue(
            ok(withHistory([entry({ outcome: 'rolled_back' })], { last_failure: 'the new gateway did not start' }))
          )
      )
      render(<HyperdriveJumpPanel />)

      const outcome = await screen.findByTestId('jump-outcome')

      expect(outcome.textContent).toContain(c.outcomeRolledBack('running subject'))
      expect(outcome.textContent).toContain('the new gateway did not start')
    })

    it('is loud, with a manual recovery, when the rollback itself failed', async () => {
      install(
        vi.fn<Jump>().mockResolvedValue(ok(withHistory([entry({ outcome: 'rollback_failed' })], { last_failure: 'x' })))
      )
      render(<HyperdriveJumpPanel />)

      const outcome = await screen.findByTestId('jump-outcome')

      expect(outcome.getAttribute('role')).toBe('alert')
      expect(outcome.textContent).toContain(c.outcomeRollbackFailed)
    })

    const REFUSED_STOP =
      'the gateway would not stop, nothing was changed: Refusing to stop the gateway: 1 live session(s) would be interrupted.'

    it('shows a last_failure loudly when the newest outcome is ok (a refused stop or a failed prepare)', async () => {
      install(vi.fn<Jump>().mockResolvedValue(ok(withHistory([entry({ outcome: 'ok' })], { last_failure: REFUSED_STOP }))))
      render(<HyperdriveJumpPanel />)

      const line = await screen.findByTestId('jump-last-failure')

      expect(line.textContent).toBe(c.lastFailure(REFUSED_STOP))
      expect(line.textContent).toBe(`Last attempt did not finish: ${REFUSED_STOP}`)
      expect(line.getAttribute('role')).toBe('alert')
      // The earlier switch outcome is still shown beside it.
      expect(screen.getByTestId('jump-outcome').textContent).toBe(c.outcomeOk('running subject'))
    })

    it('shows a last_failure loudly when there is no history at all (a failed prepare)', async () => {
      install(vi.fn<Jump>().mockResolvedValue(ok(withHistory([], { last_failure: 'prepare failed: checks did not pass' }))))
      render(<HyperdriveJumpPanel />)

      expect((await screen.findByTestId('jump-last-failure')).textContent).toBe(
        'Last attempt did not finish: prepare failed: checks did not pass'
      )
    })

    it('shows no last-attempt line when last_failure is null', async () => {
      install(vi.fn<Jump>().mockResolvedValue(ok(withHistory([entry({ outcome: 'ok' })], { last_failure: null }))))
      render(<HyperdriveJumpPanel />)
      await screen.findByTestId('jump-outcome')

      expect(screen.queryByTestId('jump-last-failure')).toBeNull()
      expect(screen.queryByText(/Last attempt did not finish/)).toBeNull()
    })

    it('does not repeat last_failure beside a rolled_back or rollback_failed outcome (it is already in that text)', async () => {
      install(
        vi.fn<Jump>().mockResolvedValue(ok(withHistory([entry({ outcome: 'rolled_back' })], { last_failure: REFUSED_STOP })))
      )
      render(<HyperdriveJumpPanel />)
      await screen.findByTestId('jump-outcome')

      expect(screen.queryByTestId('jump-last-failure')).toBeNull()
    })

    it('shows nothing when there is no history', async () => {
      install(vi.fn<Jump>().mockResolvedValue(ok(status())))
      render(<HyperdriveJumpPanel />)
      await screen.findByTestId('jump-running')

      expect(screen.queryByTestId('jump-outcome')).toBeNull()
    })
  })

  it('shows a switch refusal or failure that main kept while the panel was closed', async () => {
    install(vi.fn<Jump>().mockResolvedValue(ok(ready, { kind: 'refused', message: 'cards are running' })))
    render(<HyperdriveJumpPanel />)

    expect((await screen.findByRole('alert')).textContent).toBe(c.refused('cards are running'))
    cleanup()

    install(vi.fn<Jump>().mockResolvedValue(ok(ready, { kind: 'error', message: 'The switch did not start.' })))
    render(<HyperdriveJumpPanel />)

    expect((await screen.findByRole('alert')).textContent).toBe(`${c.failed}: The switch did not start.`)
  })

  it('takes the panel out of Closing if Desktop is still open 30 s after ACCEPTED', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })

    const jump = vi.fn<Jump>().mockImplementation(async request =>
      request.action === 'status' ? ok(ready) : { kind: 'switching' }
    )

    install(jump)
    render(<HyperdriveJumpPanel />)
    await screen.findByTestId('jump-running')

    fireEvent.click(button(c.switchNow))
    await waitFor(() => expect($confirmRequest.get()).not.toBeNull())
    settleConfirm(true)

    expect(await screen.findByText(c.closing)).toBeTruthy()
    expect(button(c.switchNow).disabled).toBe(true)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(29_000)
    })
    expect(screen.queryByText(c.closing)).not.toBeNull()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000)
    })
    expect(screen.queryByText(c.closing)).toBeNull()
    expect((await screen.findByRole('alert')).textContent).toBe(c.closeStalled)
    expect(button(c.switchNow).disabled).toBe(false)
  })

  it('shows an unreadable status instead of buttons', async () => {
    install(vi.fn<Jump>().mockResolvedValue({ kind: 'error', message: 'boom' }))
    render(<HyperdriveJumpPanel />)

    expect((await screen.findByRole('alert')).textContent).toContain('boom')
    expect(screen.queryAllByRole('button')).toHaveLength(0)
  })
})

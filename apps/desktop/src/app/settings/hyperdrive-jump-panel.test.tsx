import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { en } from '@/i18n/en'
import { $confirmRequest, settleConfirm } from '@/store/confirm'

import type { JumpRequest, JumpResult, JumpStatus } from '../../../electron/hyperdrive-jump-types'

import { HyperdriveJumpPanel } from './hyperdrive-jump-panel'
import { deriveJumpPanel } from './hyperdrive-jump-state'

const c = en.settings.about.jump

const slot = (sha: null | string, subject: null | string, prepared = true, checks_ok = true) => ({
  checks_ok,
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
    restart_pending: false,
    slots: { A: slot('aaa1111222', 'running subject'), B: slot(null, null, false, false) },
    step: null,
    upstream: { behind_count: 2, sha: 'ccc3333444', subject: 'newer subject' },
    ...over
  }
}

const ready = status({ slots: { A: slot('aaa1111222', 'running subject'), B: slot('ccc3333444', 'newer subject') } })

const wentBack = status({
  active: 'A',
  history: [{ at: '2026-12-02T10:00:00Z', by: 'desktop', from: 'bbb2222333', to: 'aaa1111222' }],
  slots: { A: slot('aaa1111222', 'running subject'), B: slot('bbb2222333', 'previous subject') },
  upstream: { behind_count: 0, sha: 'aaa1111222', subject: 'running subject' }
})

const IDLE = { failure: null, running: false }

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

    const reprepared = { ...wentBack, slots: { ...wentBack.slots, B: slot('ddd4444555', 'rebuilt') } }

    expect(deriveJumpPanel(reprepared).canGoBack).toBe(false)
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
    install(vi.fn<Jump>().mockResolvedValue({ kind: 'status', prepare: IDLE, status: status() }))
    render(<HyperdriveJumpPanel />)

    expect((await screen.findByTestId('jump-running')).textContent).toContain('running subject')
    expect(screen.getByTestId('jump-spare').textContent).toBe(c.spareEmpty)
    expect(button(c.getReady).disabled).toBe(false)
    expect(button(c.switchNow).disabled).toBe(true)
    expect(button(c.goBack).disabled).toBe(true)
  })

  it('shows a ready spare and enables only Switch now, behind a confirm naming the subject', async () => {
    const jump = vi.fn<Jump>().mockImplementation(async request =>
      request.action === 'status' ? { kind: 'status', prepare: IDLE, status: ready } : { kind: 'switching' }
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
    const jump = vi.fn<Jump>().mockResolvedValue({ kind: 'status', prepare: IDLE, status: ready })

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
      request.action === 'status' ? { kind: 'status', prepare: IDLE, status: wentBack } : { kind: 'switching' }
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

      return { kind: 'status', prepare: IDLE, status: phases[Math.min(reads++, phases.length - 1)] }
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
        ? { kind: 'status', prepare: IDLE, status: status() }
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

    const jump = vi.fn<Jump>().mockImplementation(async () => ({
      kind: 'status',
      prepare: phases[Math.min(reads++, phases.length - 1)],
      status: status()
    }))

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
        ? Promise.resolve({ kind: 'status', prepare: IDLE, status: ready })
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

  it('shows an unreadable status instead of buttons', async () => {
    install(vi.fn<Jump>().mockResolvedValue({ kind: 'error', message: 'boom' }))
    render(<HyperdriveJumpPanel />)

    expect((await screen.findByRole('alert')).textContent).toContain('boom')
    expect(screen.queryAllByRole('button')).toHaveLength(0)
  })
})

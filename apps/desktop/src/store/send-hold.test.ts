import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  $sendHold,
  holdSends,
  resetSendHolds,
  sendHoldLabel,
  sendsHeld,
  waitForSendHolds
} from './send-hold'

afterEach(() => {
  resetSendHolds()
  vi.useRealTimers()
})

describe('send hold', () => {
  it('is clear until a surface claims it, and clear again once released', () => {
    expect(sendsHeld()).toBe(false)
    expect($sendHold.get()).toBeNull()

    const release = holdSends('Opening Companion Fixture’s chat…')

    expect(sendsHeld()).toBe(true)
    expect($sendHold.get()).toEqual({ label: 'Opening Companion Fixture’s chat…' })

    release()

    expect(sendsHeld()).toBe(false)
    expect($sendHold.get()).toBeNull()
  })

  it('stays held until the LAST claim is released, showing the oldest label', () => {
    const first = holdSends('Opening one')
    const second = holdSends('Opening two')

    expect(sendHoldLabel()).toBe('Opening one')

    first()
    expect(sendsHeld()).toBe(true)
    expect(sendHoldLabel()).toBe('Opening two')

    second()
    expect(sendsHeld()).toBe(false)
  })

  it('treats a double release as a no-op', () => {
    const release = holdSends('Opening')
    const other = holdSends('Opening again')

    release()
    release()

    expect(sendsHeld()).toBe(true)
    expect(sendHoldLabel()).toBe('Opening again')

    other()
    expect(sendsHeld()).toBe(false)
  })

  it('resolves a waiter only when the last hold goes away', async () => {
    const release = holdSends('Opening')
    let resolvedWith: 'clear' | 'timeout' | 'pending' = 'pending'

    void waitForSendHolds(60_000).then(outcome => {
      resolvedWith = outcome
    })

    await Promise.resolve()
    expect(resolvedWith).toBe('pending')

    release()
    await Promise.resolve()
    expect(resolvedWith).toBe('clear')
  })

  it('resolves immediately when nothing holds the window', async () => {
    await expect(waitForSendHolds(60_000)).resolves.toBe('clear')
  })

  it('gives up on time and leaves the hold in place for the next send', async () => {
    vi.useFakeTimers()

    const release = holdSends('Opening')
    const waiting = waitForSendHolds(1_000)

    await vi.advanceTimersByTimeAsync(999)
    await expect(Promise.race([waiting, Promise.resolve('still-waiting')])).resolves.toBe('still-waiting')

    await vi.advanceTimersByTimeAsync(1)

    await expect(waiting).resolves.toBe('timeout')
    expect(sendsHeld()).toBe(true)

    release()
  })
})

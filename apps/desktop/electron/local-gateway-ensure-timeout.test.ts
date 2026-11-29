import { EventEmitter } from 'node:events'

import { afterEach, expect, test, vi } from 'vitest'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllEnvs()
  vi.doUnmock('node:child_process')
  vi.resetModules()
})

// PR 73 catch-up left a default on the options destructuring that always supplied 75 s,
// so `timeoutMs ?? defaultEnsureTimeoutMs(parentEnv)` never ran and the isolated 210 s
// path was dead. Cold interpreter start in CREATE_NO_WINDOW sandboxes was measured ~117 s.
test('isolated backend ensure uses the 210s deadline when timeoutMs is omitted', async () => {
  vi.useFakeTimers()
  vi.stubEnv('HERMES_DESKTOP_ISOLATED_BACKEND', '1')

  const child = Object.assign(new EventEmitter(), {
    stdout: new EventEmitter(),
    stderr: new EventEmitter(),
    kill: vi.fn(() => true),
  })

  vi.doMock('node:child_process', () => ({ spawn: () => child }))

  const { runGatewayEnsure } = await import('./local-gateway')

  const pending = runGatewayEnsure(
    { command: 'owned-client', args: [], env: {}, shell: false },
    '.',
    'profile',
    { HERMES_DESKTOP_ISOLATED_BACKEND: '1' },
  )

  await vi.advanceTimersByTimeAsync(76_000)
  expect(child.kill).not.toHaveBeenCalled()

  // Isolated deadline is exactly 210s — stop there so only SIGTERM has fired.
  await vi.advanceTimersByTimeAsync(210_000 - 76_000)
  expect(child.kill.mock.calls).toEqual([[]])

  // Client obeys SIGTERM: close settles as code 7 with the deadline message (not reject).
  child.emit('close', null)
  await expect(pending).resolves.toMatchObject({
    code: 7,
    stderr: expect.stringContaining('timed out'),
  })
})

test('non-isolated ensure still expires at the 75s client deadline when timeoutMs is omitted', async () => {
  vi.useFakeTimers()

  const child = Object.assign(new EventEmitter(), {
    stdout: new EventEmitter(),
    stderr: new EventEmitter(),
    kill: vi.fn(() => true),
  })

  vi.doMock('node:child_process', () => ({ spawn: () => child }))

  const { runGatewayEnsure } = await import('./local-gateway')

  const pending = runGatewayEnsure(
    { command: 'owned-client', args: [], env: {}, shell: false },
    '.',
    'profile',
    {},
  )

  await vi.advanceTimersByTimeAsync(74_000)
  expect(child.kill).not.toHaveBeenCalled()

  await vi.advanceTimersByTimeAsync(1_000)
  expect(child.kill.mock.calls).toEqual([[]])

  child.emit('close', null)
  await expect(pending).resolves.toMatchObject({
    code: 7,
    stderr: expect.stringContaining('timed out'),
  })
})

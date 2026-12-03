import { expect, it, vi } from 'vitest'

import type { JumpDeps } from './hyperdrive-jump'
import { JUMP_CHANNEL, registerHyperdriveJumpIpc } from './hyperdrive-jump-ipc'

it('answers one channel, and an untrusted payload never reaches the CLI', async () => {
  const handlers = new Map<string, (event: unknown, payload: unknown) => Promise<unknown>>()
  const fileExists = vi.fn<JumpDeps['fileExists']>(() => false)

  registerHyperdriveJumpIpc(
    { handle: (channel, fn) => void handlers.set(channel, fn as never) },
    { fileExists, hermesHome: 'C:\\h', isWindows: true } as unknown as JumpDeps
  )

  expect([...handlers.keys()]).toEqual([JUMP_CHANNEL])

  const handle = handlers.get(JUMP_CHANNEL)!

  expect(await handle({}, { action: 'prepare', to: 'x; calc' })).toEqual({ kind: 'error', message: 'Unknown update request.' })
  expect(await handle({}, 'switch')).toEqual({ kind: 'error', message: 'Unknown update request.' })
  expect(fileExists).not.toHaveBeenCalled()
  expect(await handle({}, { action: 'status' })).toEqual({ kind: 'no-slots' })
})

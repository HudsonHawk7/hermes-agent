import path from 'node:path'

import { describe, expect, it, vi } from 'vitest'

import {
  createJumpDoor,
  type JumpChild,
  type JumpDeps,
  type JumpSpawnOptions,
  jumpPaths,
  normalizeJumpRequest,
  parseJumpStatus
} from './hyperdrive-jump'

const HOME = path.join('C:', 'Users', 'someone', 'AppData', 'Local', 'hermes')
const paths = jumpPaths(HOME, true)

const STATUS = {
  active: 'A',
  busy: false,
  history: [{ at: '2026-12-02T10:00:00Z', by: 'desktop', from: 'aaa1111', to: 'bbb2222' }],
  restart_pending: false,
  slots: {
    A: { checks_ok: true, prepared: true, prepared_at: '2026-12-01T10:00:00Z', sha: 'aaa1111', subject: 'old subject' },
    B: { checks_ok: false, prepared: false, prepared_at: null, sha: null, subject: null }
  },
  step: null,
  upstream: { behind_count: 3, sha: 'ccc3333', subject: 'new subject' }
}

type ExitListener = (code: null | number) => void

interface FakeLaunch {
  args: string[]
  command: string
  options: JumpSpawnOptions
}

function harness(opts: {
  activeChats?: number
  exitWith?: null | number
  logText?: string
  slots?: boolean
  statusOut?: { code: null | number; stderr: string; stdout: string }
} = {}) {
  const launches: FakeLaunch[] = []
  const copies: Array<[string, string]> = []
  const quit = vi.fn<() => void>()
  const unref = vi.fn<() => void>()
  const runs: Array<{ args: string[]; command: string; options: Record<string, unknown> }> = []

  const files = new Set<string>([paths.launcherSource])

  if (opts.slots !== false) {
    files.add(paths.stateFile)
  }

  const deps: JumpDeps = {
    activeChatCount: () => opts.activeChats ?? 0,
    comSpec: 'cmd.exe',
    ensureHelper: (source, dest) => {
      copies.push([source, dest])
    },
    fileExists: file => files.has(file),
    hermesHome: HOME,
    isWindows: true,
    openLog: () => 7,
    quit,
    readLog: () => opts.logText ?? '',
    runCapture: async (command, args, options) => {
      runs.push({ args, command, options: { ...options } })

      return opts.statusOut ?? { code: 0, stderr: '', stdout: JSON.stringify(STATUS) }
    },
    // A launch with no scripted exit is still running when the grace period ends.
    sleepMs: () => (opts.exitWith === undefined ? Promise.resolve() : new Promise<void>(() => undefined)),
    spawn: (command, args, options) => {
      launches.push({ args, command, options })

      const listeners: ExitListener[] = []

      const child: JumpChild = {
        once: ((event: string, listener: ExitListener) => {
          if (event === 'exit') {
            listeners.push(listener)
          }
        }) as JumpChild['once'],
        unref
      }

      if (opts.exitWith !== undefined) {
        queueMicrotask(() => listeners.forEach(l => l(opts.exitWith ?? null)))
      }

      return child
    }
  }

  return { copies, deps, launches, quit, runs, unref }
}

describe('jump paths', () => {
  it('puts the helper under slots\\.jump, outside both slots', () => {
    expect(paths.helper).toBe(path.join(HOME, 'slots', '.jump', 'hermes-jump.cmd'))
    expect(paths.helper.startsWith(path.join(HOME, 'slots', 'A'))).toBe(false)
    expect(paths.helper.startsWith(path.join(HOME, 'slots', 'B'))).toBe(false)
    expect(paths.helper.startsWith(path.join(HOME, 'hermes-agent'))).toBe(false)
  })
})

describe('parseJumpStatus', () => {
  it('reads a full status', () => {
    expect(parseJumpStatus(JSON.stringify(STATUS))).toEqual(STATUS)
  })

  it('reads a status with no upstream and a running step', () => {
    const parsed = parseJumpStatus(JSON.stringify({ ...STATUS, busy: true, step: 'Building Desktop', upstream: null }))

    expect(parsed?.busy).toBe(true)
    expect(parsed?.step).toBe('Building Desktop')
    expect(parsed?.upstream).toBeNull()
  })

  it.each(['', 'not json', '[]', '{"active":"C","slots":{}}', '{"active":"A","slots":{"A":{}}}'])('rejects %j', raw => {
    expect(parseJumpStatus(raw)).toBeNull()
  })
})

describe('normalizeJumpRequest', () => {
  it('accepts the four actions', () => {
    expect(normalizeJumpRequest({ action: 'status' })).toEqual({ action: 'status' })
    expect(normalizeJumpRequest({ action: 'switch' })).toEqual({ action: 'switch' })
    expect(normalizeJumpRequest({ action: 'back' })).toEqual({ action: 'back' })
    expect(normalizeJumpRequest({ action: 'prepare' })).toEqual({ action: 'prepare' })
    expect(normalizeJumpRequest({ action: 'prepare', to: 'ccc3333' })).toEqual({ action: 'prepare', to: 'ccc3333' })
  })

  it.each([
    null,
    'switch',
    { action: 'rm' },
    { action: 'prepare', to: 'main; calc' },
    { action: 'prepare', to: '"&calc' },
    { action: 'prepare', to: 42 },
    { action: 'prepare', to: 'abc' }
  ])('refuses %j', payload => {
    expect(normalizeJumpRequest(payload)).toBeNull()
  })
})

describe('the jump door', () => {
  it('says no-slots and spawns nothing on today\'s single-folder layout', async () => {
    const h = harness({ slots: false })
    const door = createJumpDoor(h.deps)

    expect(await door({ action: 'status' })).toEqual({ kind: 'no-slots' })
    expect(await door({ action: 'prepare' })).toEqual({ kind: 'no-slots' })
    expect(await door({ action: 'switch' })).toEqual({ kind: 'no-slots' })
    expect(h.runs).toHaveLength(0)
    expect(h.launches).toHaveLength(0)
    expect(h.copies).toHaveLength(0)
    expect(h.quit).not.toHaveBeenCalled()
  })

  it('reads status through the staged helper, hidden', async () => {
    const h = harness()
    const result = await createJumpDoor(h.deps)({ action: 'status' })

    expect(result).toEqual({ kind: 'status', status: STATUS })
    expect(h.copies).toEqual([[paths.launcherSource, paths.helper]])
    expect(h.runs).toHaveLength(1)
    expect(h.runs[0].command).toBe('cmd.exe')
    expect(h.runs[0].args).toEqual(['/d', '/s', '/c', `""${paths.helper}" jump status --json"`])
    expect(h.runs[0].options).toMatchObject({ cwd: paths.jumpDir, windowsHide: true, windowsVerbatimArguments: true })
  })

  it('shows a REFUSED line verbatim and an unreadable status as an error', async () => {
    const refused = harness({ statusOut: { code: 2, stderr: 'REFUSED: another update is running\n', stdout: '' } })

    expect(await createJumpDoor(refused.deps)({ action: 'status' })).toEqual({
      kind: 'refused',
      reason: 'another update is running'
    })

    const garbled = harness({ statusOut: { code: 0, stderr: '', stdout: 'oops' } })
    const result = await createJumpDoor(garbled.deps)({ action: 'status' })

    expect(result.kind).toBe('error')
  })

  it('prepare spawns detached and hidden from the helper outside the slots, with the contract argv', async () => {
    const h = harness()
    const result = await createJumpDoor(h.deps)({ action: 'prepare', to: 'ccc3333' })

    expect(result).toEqual({ kind: 'started' })
    expect(h.launches).toHaveLength(1)

    const [launch] = h.launches

    expect(launch.command).toBe('cmd.exe')
    expect(launch.args).toEqual(['/d', '/s', '/c', `""${paths.helper}" jump prepare --to ccc3333 --apply"`])
    expect(launch.options).toMatchObject({
      cwd: paths.jumpDir,
      detached: true,
      stdio: ['ignore', 7, 7],
      windowsHide: true
    })
    expect(launch.options.cwd.startsWith(path.join(HOME, 'slots', 'A'))).toBe(false)
    expect(launch.options.cwd.startsWith(path.join(HOME, 'slots', 'B'))).toBe(false)
    expect(h.unref).toHaveBeenCalled()
    expect(h.quit).not.toHaveBeenCalled()
  })

  it('prepare without a target omits --to', async () => {
    const h = harness()

    await createJumpDoor(h.deps)({ action: 'prepare' })

    expect(h.launches[0].args[3]).toBe(`""${paths.helper}" jump prepare --apply"`)
  })

  it('switch and back launch the relaunch argv, then quit Desktop', async () => {
    for (const action of ['switch', 'back'] as const) {
      const h = harness()
      const result = await createJumpDoor(h.deps)({ action })

      expect(result).toEqual({ kind: 'switching' })
      expect(h.launches[0].args[3]).toBe(`""${paths.helper}" jump ${action} --apply --relaunch-desktop"`)
      expect(h.launches[0].options).toMatchObject({ detached: true, windowsHide: true })
      expect(h.quit).toHaveBeenCalledTimes(1)
    }
  })

  it('a refusal (exit 2) is shown verbatim and Desktop stays open', async () => {
    const h = harness({ exitWith: 2, logText: 'checking\nREFUSED: the spare copy was re-prepared\n' })
    const result = await createJumpDoor(h.deps)({ action: 'switch' })

    expect(result).toEqual({ kind: 'refused', reason: 'the spare copy was re-prepared' })
    expect(h.quit).not.toHaveBeenCalled()
  })

  it('any other early failure is an error and Desktop stays open', async () => {
    const h = harness({ exitWith: 1, logText: 'Traceback: boom\n' })
    const result = await createJumpDoor(h.deps)({ action: 'switch' })

    expect(result).toEqual({ kind: 'error', message: 'Traceback: boom' })
    expect(h.quit).not.toHaveBeenCalled()
  })

  it('refuses a switch while a chat turn is running, before spawning anything', async () => {
    const h = harness({ activeChats: 2 })
    const result = await createJumpDoor(h.deps)({ action: 'switch' })

    expect(result).toEqual({ kind: 'refused', reason: '2 chats are still working. Let them finish, then switch.' })
    expect(h.launches).toHaveLength(0)
    expect(h.quit).not.toHaveBeenCalled()
  })

  it('a missing launcher is an error, not a spawn', async () => {
    const h = harness()

    h.deps.fileExists = file => file === paths.stateFile

    const result = await createJumpDoor(h.deps)({ action: 'prepare' })

    expect(result.kind).toBe('error')
    expect(h.launches).toHaveLength(0)
  })

  it('refuses a helper path that cmd.exe would reinterpret', async () => {
    const h = harness()
    const unsafe = path.join('C:', 'Users', 'a&b', 'hermes')

    h.deps.hermesHome = unsafe
    h.deps.fileExists = () => true

    const result = await createJumpDoor(h.deps)({ action: 'prepare' })

    expect(result.kind).toBe('error')
    expect(h.launches).toHaveLength(0)
  })
})

import path from 'node:path'

import { describe, expect, it, vi } from 'vitest'

import {
  createJumpDoor,
  type JumpChild,
  type JumpDeps,
  jumpPaths,
  type JumpSpawnOptions,
  normalizeJumpRequest,
  parseJumpStatus
} from './hyperdrive-jump'

const HOME = path.join('C:', 'Users', 'someone', 'AppData', 'Local', 'hermes')
const paths = jumpPaths(HOME, true)

const STATUS = {
  active: 'A',
  busy: false,
  history: [
    {
      at: '2026-12-02T10:00:00Z',
      by: 'desktop',
      from: 'aaa1111',
      kind: 'switch',
      outcome: 'ok',
      to: 'bbb2222'
    }
  ],
  last_failure: null,
  restart_pending: false,
  schema: 1,
  slots: {
    A: {
      checks_ok: true,
      last_ran_sha: 'aaa1111',
      prepared: true,
      prepared_at: '2026-12-01T10:00:00Z',
      sha: 'aaa1111',
      subject: 'old subject'
    },
    B: { checks_ok: false, last_ran_sha: null, prepared: false, prepared_at: null, sha: null, subject: null }
  },
  step: null,
  upstream: { behind_count: 3, sha: 'ccc3333', subject: 'new subject' }
}

type Listener = (arg: never) => void

interface FakeLaunch {
  args: string[]
  command: string
  options: JumpSpawnOptions
}

interface HarnessOptions {
  activeChats?: number
  /** Chat counts for the 2nd, 3rd... call to activeChatCount (the first call uses `activeChats`). */
  chatsLater?: number
  /** Did the process-tree kill succeed? Default true. */
  killOk?: boolean
  /** The helper ends with this code once fake time reaches `atMs` (seen on the next log read). */
  end?: { atMs: number; code: number }
  /** The helper's log as a function of fake elapsed milliseconds. */
  log?: (elapsedMs: number) => string
  slots?: boolean
  statusOut?: { code: null | number; stderr: string; stdout: string }
}

function harness(opts: HarnessOptions = {}) {
  const launches: FakeLaunch[] = []
  const quit = vi.fn<() => void>()
  const unref = vi.fn<() => void>()
  const killed: Array<number | undefined> = []
  const runs: Array<{ args: string[]; command: string; options: Record<string, unknown> }> = []
  const listeners: Record<string, Listener[]> = {}
  let elapsed = 0
  let ended = false
  let chatCalls = 0

  const files = new Set<string>([paths.launcher])

  if (opts.slots !== false) {
    files.add(paths.stateFile)
  }

  const fire = (event: string, arg: unknown) => (listeners[event] ?? []).forEach(l => (l as (a: unknown) => void)(arg))

  const deps: JumpDeps = {
    activeChatCount: () => (chatCalls++ === 0 ? (opts.activeChats ?? 0) : (opts.chatsLater ?? opts.activeChats ?? 0)),
    desktopPid: 4321,
    fileExists: file => files.has(file),
    hermesHome: HOME,
    isWindows: true,
    killTree: async child => {
      killed.push(child.pid)

      return opts.killOk ?? true
    },
    openLog: () => 7,
    quit,
    readLog: () => {
      if (opts.end && !ended && elapsed >= opts.end.atMs) {
        ended = true
        fire('exit', opts.end.code)
      }

      return opts.log?.(elapsed) ?? ''
    },
    runCapture: async (command, args, options) => {
      runs.push({ args, command, options: { ...options } })

      return opts.statusOut ?? { code: 0, stderr: '', stdout: JSON.stringify(STATUS) }
    },
    sleepMs: async ms => {
      elapsed += ms
    },
    spawn: (command, args, options) => {
      launches.push({ args, command, options })

      const child: JumpChild = {
        once: ((event: string, listener: Listener) => {
          ;(listeners[event] ??= []).push(listener)
        }) as JumpChild['once'],
        pid: 4242,
        unref
      }

      return child
    }
  }

  return { deps, files, fire, killed, launches, quit, runs, unref }
}

const argv = (rest: string): string[] => rest.split(' ')

describe('jump paths', () => {
  it('runs bin\\hermes.exe directly: no cmd.exe, no shell, no .cmd fallback', async () => {
    const h = harness()

    // An old bin\\hermes.cmd sits beside the exe on a converted home; it must never be chosen.
    h.files.add(path.join(HOME, 'bin', 'hermes.cmd'))
    await createJumpDoor(h.deps)({ action: 'status' })

    expect(h.runs[0].command).toBe(paths.launcher)
    expect(h.runs[0].command.endsWith('hermes.exe')).toBe(true)
    expect(h.runs[0].args).not.toContain('/c')
    expect(JSON.stringify(h.runs[0])).not.toContain('cmd')
  })

  it('a home with only the old bin\\hermes.cmd gets "Hermes launcher not found" and spawns nothing', async () => {
    const h = harness()

    h.files.delete(paths.launcher)
    h.files.add(path.join(HOME, 'bin', 'hermes.cmd'))

    const door = createJumpDoor(h.deps)
    const missing = { kind: 'error', message: `Hermes launcher not found: ${paths.launcher}` }

    expect(await door({ action: 'status' })).toEqual(missing)
    expect(await door({ action: 'prepare' })).toEqual(missing)
    expect(await door({ action: 'switch' })).toEqual(missing)
    expect(h.runs).toHaveLength(0)
    expect(h.launches).toHaveLength(0)
  })

  it('runs the published launcher in place, outside both slots, with no staged copy', () => {
    expect(paths.launcher).toBe(path.join(HOME, 'bin', 'hermes.exe'))
    expect('launchers' in paths).toBe(false)
    expect(paths.launcher.startsWith(path.join(HOME, 'slots'))).toBe(false)
    expect(paths.launcher.startsWith(path.join(HOME, 'hermes-agent'))).toBe(false)
    expect('helper' in paths).toBe(false)
  })

  it('keeps its logs under slots\\.jump', () => {
    expect(paths.jumpDir).toBe(path.join(HOME, 'slots', '.jump'))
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

  it('reads the history kind and outcome, and a null last_failure or a text one', () => {
    const parsed = parseJumpStatus(
      JSON.stringify({
        ...STATUS,
        history: [{ ...STATUS.history[0], kind: 'back', outcome: 'rolled_back' }],
        last_failure: 'checks failed on the new copy'
      })
    )

    expect(parsed?.history[0]).toMatchObject({ kind: 'back', outcome: 'rolled_back' })
    expect(parsed?.last_failure).toBe('checks failed on the new copy')
  })

  it('keeps last_ran_sha, and reads a slot that does not exist as nulls', () => {
    const parsed = parseJumpStatus(JSON.stringify(STATUS))

    expect(parsed?.slots.A.last_ran_sha).toBe('aaa1111')
    expect(parsed?.slots.B).toEqual(STATUS.slots.B)
  })

  it.each([
    '',
    'not json',
    '[]',
    '{"active":"C","slots":{}}',
    '{"active":"A","slots":{"A":{}}}',
    JSON.stringify({ ...STATUS, schema: 2 }),
    JSON.stringify({ ...STATUS, schema: undefined }),
    // J1's older flat shape (active_sha / other_state, no slots map) is not the contract.
    JSON.stringify({ active: 'A', active_sha: 'aaa1111', history: [], other: 'B', other_state: {}, restart_pending: false })
  ])('rejects %j', raw => {
    expect(parseJumpStatus(raw)).toBeNull()
  })

  it('drops a history entry whose kind or outcome is not in the contract', () => {
    const parsed = parseJumpStatus(
      JSON.stringify({
        ...STATUS,
        history: [STATUS.history[0], { ...STATUS.history[0], outcome: 'exploded' }, { ...STATUS.history[0], kind: 'x' }]
      })
    )

    expect(parsed?.history).toHaveLength(1)
  })
})

describe('normalizeJumpRequest', () => {
  it('accepts the four actions', () => {
    expect(normalizeJumpRequest({ action: 'status' })).toEqual({ action: 'status' })
    expect(normalizeJumpRequest({ action: 'switch' })).toEqual({ action: 'switch' })
    expect(normalizeJumpRequest({ action: 'back' })).toEqual({ action: 'back' })
    expect(normalizeJumpRequest({ action: 'prepare' })).toEqual({ action: 'prepare' })
    expect(normalizeJumpRequest({ action: 'prepare', to: 'ccc3333' })).toEqual({ action: 'prepare', to: 'ccc3333' })
    expect(normalizeJumpRequest({ action: 'status', fetch: true })).toEqual({ action: 'status', fetch: true })
    expect(normalizeJumpRequest({ action: 'layout' })).toEqual({ action: 'layout' })
  })

  it('treats any fetch other than true as a plain status read', () => {
    expect(normalizeJumpRequest({ action: 'status', fetch: 'yes' })).toEqual({ action: 'status' })
    expect(normalizeJumpRequest({ action: 'status', fetch: false })).toEqual({ action: 'status' })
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
  it("says no-slots and spawns nothing on today's single-folder layout", async () => {
    const h = harness({ slots: false })
    const door = createJumpDoor(h.deps)

    expect(await door({ action: 'status' })).toEqual({ kind: 'no-slots' })
    expect(await door({ action: 'prepare' })).toEqual({ kind: 'no-slots' })
    expect(await door({ action: 'switch' })).toEqual({ kind: 'no-slots' })
    expect(h.runs).toHaveLength(0)
    expect(h.launches).toHaveLength(0)
    expect(h.quit).not.toHaveBeenCalled()
  })

  it('reads status through the launcher, hidden', async () => {
    const h = harness()
    const result = await createJumpDoor(h.deps)({ action: 'status' })

    expect(result).toEqual({ kind: 'status', last: null, prepare: { failure: null, running: false }, status: STATUS })
    expect(h.runs).toHaveLength(1)
    expect(h.runs[0].command).toBe(paths.launcher)
    expect(h.runs[0].args).toEqual(argv('jump status --json'))
    expect(h.runs[0].options).toMatchObject({ cwd: HOME, windowsHide: true })
    expect(h.runs[0].options).not.toHaveProperty('windowsVerbatimArguments')
  })

  it('asks the CLI to refresh upstream only when the request says fetch', async () => {
    const h = harness()
    const door = createJumpDoor(h.deps)

    await door({ action: 'status', fetch: true })
    await door({ action: 'status' })

    expect(h.runs[0].args).toEqual(argv('jump status --json --fetch'))
    expect(h.runs[1].args).toEqual(argv('jump status --json'))
    expect(Number(h.runs[0].options.timeoutMs)).toBeGreaterThan(Number(h.runs[1].options.timeoutMs))
  })

  it('shows a REFUSED line verbatim and an unreadable status as an error', async () => {
    const refused = harness({ statusOut: { code: 2, stderr: 'REFUSED: another update is running\n', stdout: '' } })

    expect(await createJumpDoor(refused.deps)({ action: 'status' })).toEqual({
      kind: 'refused',
      reason: 'another update is running'
    })

    const garbled = harness({ statusOut: { code: 0, stderr: '', stdout: 'oops' } })

    expect((await createJumpDoor(garbled.deps)({ action: 'status' })).kind).toBe('error')
  })

  describe('prepare', () => {
    it('spawns hidden, NOT detached on Windows, from outside the slots, with the contract argv', async () => {
      const h = harness()
      const result = await createJumpDoor(h.deps)({ action: 'prepare', to: 'ccc3333' })

      expect(result).toEqual({ kind: 'started' })
      expect(h.launches).toHaveLength(1)

      const [launch] = h.launches

      expect(launch.command).toBe(paths.launcher)
      expect(launch.args).toEqual(argv('jump prepare --to ccc3333 --apply'))
      expect(launch.options).toMatchObject({
        cwd: HOME,
        stdio: ['ignore', 7, 7],
        windowsHide: true
      })
      expect(launch.options).not.toHaveProperty('detached')
      expect(launch.options.cwd.startsWith(path.join(HOME, 'slots'))).toBe(false)
      expect(h.unref).toHaveBeenCalled()
      expect(h.quit).not.toHaveBeenCalled()
    })

    it('without a target omits --to', async () => {
      const h = harness()

      await createJumpDoor(h.deps)({ action: 'prepare' })

      expect(h.launches[0].args).toEqual(argv('jump prepare --apply'))
    })

    it('reports the helper as running until it exits, then its refusal or success on the next status', async () => {
      const h = harness({ log: () => 'REFUSED: another update is running\n' })
      const door = createJumpDoor(h.deps)

      await door({ action: 'prepare' })
      expect(await door({ action: 'status' })).toMatchObject({ prepare: { failure: null, running: true } })
      expect(await door({ action: 'prepare' })).toEqual({
        kind: 'refused',
        reason: 'An update is already being prepared.'
      })

      h.fire('exit', 2)
      expect(await door({ action: 'status' })).toMatchObject({
        prepare: { failure: 'another update is running', running: false }
      })

      await door({ action: 'prepare' })
      h.fire('exit', 0)
      expect(await door({ action: 'status' })).toMatchObject({ prepare: { failure: null, running: false } })
    })
  })

  describe('switch and back handshake', () => {
    it.each(['switch', 'back'] as const)('%s passes the contract argv, including the Desktop pid', async action => {
      const h = harness({ log: () => 'ACCEPTED\n' })

      await createJumpDoor(h.deps)({ action })

      expect(h.launches[0].args).toEqual(argv(`jump ${action} --apply --relaunch-desktop --desktop-pid 4321`))
      expect(h.launches[0].options).toMatchObject({ windowsHide: true })
      expect(h.launches[0].options).not.toHaveProperty('windowsVerbatimArguments')
    })

    it.each(['switch', 'back'] as const)('%s quits Desktop on ACCEPTED', async action => {
      const h = harness({ log: () => 'checking the spare copy\nACCEPTED\n' })
      const result = await createJumpDoor(h.deps)({ action })

      expect(result).toEqual({ kind: 'switching' })
      expect(h.quit).toHaveBeenCalledTimes(1)
      expect(h.unref).toHaveBeenCalled()
      expect(h.killed).toEqual([])
    })

    it('still quits when ACCEPTED arrives after a slow start (10 s of fake time)', async () => {
      const h = harness({ log: ms => (ms >= 10_000 ? 'ACCEPTED\n' : 'waiting for the quiet window\n') })
      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result).toEqual({ kind: 'switching' })
      expect(h.quit).toHaveBeenCalledTimes(1)
    })

    it('a REFUSED line is shown verbatim and Desktop stays open', async () => {
      const h = harness({ log: () => 'checking\nREFUSED: the spare copy was re-prepared\n' })
      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result).toEqual({ kind: 'refused', reason: 'the spare copy was re-prepared' })
      expect(h.quit).not.toHaveBeenCalled()
    })

    it('exit code 2 is a refusal, and Desktop stays open', async () => {
      const h = harness({ end: { atMs: 0, code: 2 }, log: () => 'cards are running\n' })
      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result).toEqual({ kind: 'refused', reason: 'cards are running' })
      expect(h.quit).not.toHaveBeenCalled()
    })

    it('any other exit before ACCEPTED shows the log tail and keeps Desktop open', async () => {
      const h = harness({ end: { atMs: 500, code: 1 }, log: () => 'Traceback: boom\n' })
      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result).toEqual({ kind: 'error', message: 'Traceback: boom' })
      expect(h.quit).not.toHaveBeenCalled()
    })

    it('exiting 0 without ACCEPTED is not an acceptance', async () => {
      const h = harness({ end: { atMs: 0, code: 0 }, log: () => 'done?\n' })
      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result.kind).toBe('error')
      expect(h.quit).not.toHaveBeenCalled()
    })

    it('after 120 s with neither line it kills the helper tree, says so, and keeps Desktop open', async () => {
      const h = harness({ log: () => 'still thinking\n' })
      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result).toEqual({ kind: 'error', message: 'The switch did not start. still thinking' })
      expect(h.killed).toEqual([4242])
      expect(h.quit).not.toHaveBeenCalled()
    })

    it('does not give up before 120 s', async () => {
      const h = harness({ log: ms => (ms >= 119_000 ? 'ACCEPTED\n' : '') })
      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result).toEqual({ kind: 'switching' })
      expect(h.killed).toEqual([])
    })

    it('re-checks chats when ACCEPTED arrives: a chat started during the wait cancels the switch and keeps Desktop open', async () => {
      const h = harness({ chatsLater: 1, log: ms => (ms >= 5_000 ? 'ACCEPTED\n' : 'waiting\n') })
      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result).toEqual({ kind: 'refused', reason: 'A chat started; switch cancelled' })
      expect(h.killed).toEqual([4242])
      expect(h.quit).not.toHaveBeenCalled()
    })

    it('a chat-cancelled switch whose helper cannot be stopped says so', async () => {
      const h = harness({ chatsLater: 2, killOk: false, log: () => 'ACCEPTED\n' })
      const result = await createJumpDoor(h.deps)({ action: 'back' })

      expect(result.kind).toBe('error')
      expect(JSON.stringify(result)).toContain('A chat started; switch cancelled')
      expect(JSON.stringify(result)).toContain('could not stop the switch helper (pid 4242)')
      expect(h.quit).not.toHaveBeenCalled()
    })

    it('a failed kill after the 120 s timeout is reported with the pid', async () => {
      const h = harness({ killOk: false, log: () => 'still thinking\n' })
      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result.kind).toBe('error')
      expect(JSON.stringify(result)).toContain('The switch did not start')
      expect(JSON.stringify(result)).toContain('could not stop the switch helper (pid 4242)')
      expect(h.quit).not.toHaveBeenCalled()
    })

    it('a REFUSED line counts only once it is newline-terminated', async () => {
      const h = harness({
        log: ms => (ms < 1_000 ? 'REFUSED: the spare cop' : 'REFUSED: the spare copy was re-prepared\n')
      })

      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result).toEqual({ kind: 'refused', reason: 'the spare copy was re-prepared' })
    })

    it('a partial REFUSED line is taken as written once the helper has exited', async () => {
      const h = harness({ end: { atMs: 500, code: 2 }, log: () => 'REFUSED: cards are runn' })
      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result).toEqual({ kind: 'refused', reason: 'cards are runn' })
    })

    it('refuses while a chat turn is running, before spawning anything', async () => {
      const h = harness({ activeChats: 2 })
      const result = await createJumpDoor(h.deps)({ action: 'switch' })

      expect(result).toEqual({ kind: 'refused', reason: '2 chats are still working. Let them finish, then switch.' })
      expect(h.launches).toHaveLength(0)
      expect(h.quit).not.toHaveBeenCalled()
    })
  })

  describe('the last switch result and the layout check', () => {
    it('keeps a refused switch in main and hands it to the next status read, once', async () => {
      const h = harness({ log: () => 'REFUSED: cards are running\n' })
      const door = createJumpDoor(h.deps)

      expect(await door({ action: 'switch' })).toEqual({ kind: 'refused', reason: 'cards are running' })

      const first = await door({ action: 'status' })
      const second = await door({ action: 'status' })

      expect(first).toMatchObject({ kind: 'status', last: { kind: 'refused', message: 'cards are running' } })
      expect(second).toMatchObject({ kind: 'status', last: null })
    })

    it('keeps a timeout (error) the same way, and an accepted switch leaves nothing behind', async () => {
      const slow = harness({ log: () => 'still thinking\n' })
      const door = createJumpDoor(slow.deps)

      await door({ action: 'switch' })
      expect(await door({ action: 'status' })).toMatchObject({
        last: { kind: 'error', message: 'The switch did not start. still thinking' }
      })

      const fine = harness({ log: () => 'ACCEPTED\n' })
      const fineDoor = createJumpDoor(fine.deps)

      await fineDoor({ action: 'switch' })
      expect(await fineDoor({ action: 'status' })).toMatchObject({ last: null })
    })

    it('layout says whether the slots state file exists, without running anything', async () => {
      const slotted = harness()
      const flat = harness({ slots: false })

      expect(await createJumpDoor(slotted.deps)({ action: 'layout' })).toEqual({ kind: 'layout', slotted: true })
      expect(await createJumpDoor(flat.deps)({ action: 'layout' })).toEqual({ kind: 'layout', slotted: false })
      expect(slotted.runs).toHaveLength(0)
      expect(slotted.launches).toHaveLength(0)
    })

    it('a flat install never reaches the CLI, so its plain-text no-slots output is never parsed', async () => {
      const h = harness({ slots: false, statusOut: { code: 2, stderr: '', stdout: 'not on slots' } })

      expect(await createJumpDoor(h.deps)({ action: 'status', fetch: true })).toEqual({ kind: 'no-slots' })
      expect(h.runs).toHaveLength(0)
    })
  })

  it('a missing launcher is an error, not a spawn', async () => {
    const h = harness()

    h.deps.fileExists = file => file === paths.stateFile

    const result = await createJumpDoor(h.deps)({ action: 'prepare' })

    expect(result.kind).toBe('error')
    expect(h.launches).toHaveLength(0)
  })

  it('a home path with spaces or shell characters is passed as the command, never parsed', async () => {
    const h = harness()
    const odd = path.join('C:', 'Users', 'a&b c', 'hermes')
    const oddPaths = jumpPaths(odd, true)

    h.deps.hermesHome = odd
    h.deps.fileExists = file => file === oddPaths.stateFile || file === oddPaths.launcher

    expect(await createJumpDoor(h.deps)({ action: 'prepare' })).toEqual({ kind: 'started' })
    expect(h.launches[0].command).toBe(oddPaths.launcher)
    expect(h.launches[0].args).toEqual(argv('jump prepare --apply'))
  })
})

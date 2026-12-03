// The Desktop door for Hyperdrive Jump (`hermes jump`). Desktop never edits a slot: it reads status,
// starts `prepare`, and hands `switch` / `back` to a detached helper that outlives this process.
// Every side effect sits behind `JumpDeps`, so vitest drives the real decisions with fakes.

import path from 'node:path'

import type { JumpRequest, JumpResult, JumpSlot, JumpSlotName, JumpStatus } from './hyperdrive-jump-types'

const SLOT_NAMES: readonly JumpSlotName[] = ['A', 'B']
// A hex sha only: the value is placed on a cmd.exe command line.
const SHA_PATTERN = /^[0-9a-f]{7,64}$/i
// cmd.exe re-parses its command line, so a path with any of these would change the command.
const CMD_UNSAFE_PATH = /["%&|<>^\r\n]/
const REFUSED_PATTERN = /^REFUSED:\s*(.+?)\s*$/m
const REFUSED_EXIT_CODE = 2
const STATUS_TIMEOUT_MS = 15_000
// A refusal (not prepared, another update running, cards running) arrives at once. A launch still alive
// after this long is the long-running work itself.
const REFUSAL_GRACE_MS = 4_000
const LOG_TAIL_CHARS = 600

export interface JumpPaths {
  helper: string
  jumpDir: string
  launcherSource: string
  slotsDir: string
  stateFile: string
}

export function jumpPaths(hermesHome: string, isWindows: boolean): JumpPaths {
  const slotsDir = path.join(hermesHome, 'slots')
  const jumpDir = path.join(slotsDir, '.jump')
  const ext = isWindows ? '.cmd' : ''

  return {
    helper: path.join(jumpDir, `hermes-jump${ext}`),
    jumpDir,
    launcherSource: path.join(hermesHome, 'bin', `hermes${ext}`),
    slotsDir,
    stateFile: path.join(slotsDir, 'state.json')
  }
}

/** The part of a spawned child the door needs. `child_process.ChildProcess` satisfies it. */
export interface JumpChild {
  once(event: 'error', listener: (error: Error) => void): unknown
  once(event: 'exit', listener: (code: null | number) => void): unknown
  unref(): void
}

export interface JumpSpawnOptions {
  cwd: string
  detached: true
  stdio: ['ignore', number, number]
  windowsHide: true
  windowsVerbatimArguments?: true
}

export interface JumpCaptureOptions {
  cwd: string
  timeoutMs: number
  windowsHide: true
  windowsVerbatimArguments?: true
}

export interface JumpCaptureResult {
  code: null | number
  stderr: string
  stdout: string
}

export interface JumpDeps {
  /** Chats with a turn in flight. A switch stops the gateway, so it never starts over live work. */
  activeChatCount: () => number
  /** Copy `source` to `dest` when `dest` is missing or differs. Creates the parent directory. */
  ensureHelper: (source: string, dest: string) => void
  fileExists: (file: string) => boolean
  hermesHome: string
  isWindows: boolean
  /** Open a fresh log file for a launch's stdout and stderr; returns its descriptor. */
  openLog: (file: string) => number
  /** Run a command to completion with piped output (status only). */
  runCapture: (command: string, args: string[], options: JumpCaptureOptions) => Promise<JumpCaptureResult>
  quit: () => void
  readLog: (file: string) => string
  /** Wait; injected so tests do not sleep. */
  sleepMs?: (ms: number) => Promise<void>
  spawn: (command: string, args: string[], options: JumpSpawnOptions) => JumpChild
  comSpec?: string
}

interface Invocation {
  args: string[]
  command: string
  verbatim: boolean
}

export function parseJumpStatus(stdout: string): JumpStatus | null {
  let raw: unknown

  try {
    raw = JSON.parse(stdout)
  } catch {
    return null
  }

  if (!raw || typeof raw !== 'object') {
    return null
  }

  const value = raw as Record<string, unknown>
  const slotsRaw = value.slots as Record<string, unknown> | undefined

  if (!SLOT_NAMES.includes(value.active as JumpSlotName) || !slotsRaw || typeof slotsRaw !== 'object') {
    return null
  }

  const slots = {} as Record<JumpSlotName, JumpSlot>

  for (const name of SLOT_NAMES) {
    const slot = slotsRaw[name]

    if (!slot || typeof slot !== 'object') {
      return null
    }

    slots[name] = normalizeSlot(slot as Record<string, unknown>)
  }

  return {
    active: value.active as JumpSlotName,
    busy: value.busy === true,
    history: Array.isArray(value.history) ? value.history.flatMap(normalizeHistory) : [],
    restart_pending: value.restart_pending === true,
    slots,
    step: typeof value.step === 'string' && value.step ? value.step : null,
    upstream: normalizeUpstream(value.upstream)
  }
}

const text = (v: unknown): null | string => (typeof v === 'string' && v ? v : null)

function normalizeSlot(slot: Record<string, unknown>): JumpSlot {
  return {
    checks_ok: slot.checks_ok === true,
    prepared: slot.prepared === true,
    prepared_at: text(slot.prepared_at),
    sha: text(slot.sha),
    subject: text(slot.subject)
  }
}

function normalizeHistory(entry: unknown): JumpStatus['history'] {
  if (!entry || typeof entry !== 'object') {
    return []
  }

  const e = entry as Record<string, unknown>

  return [{ at: text(e.at) ?? '', by: text(e.by) ?? '', from: text(e.from) ?? '', to: text(e.to) ?? '' }]
}

function normalizeUpstream(upstream: unknown): JumpStatus['upstream'] {
  if (!upstream || typeof upstream !== 'object') {
    return null
  }

  const u = upstream as Record<string, unknown>
  const sha = text(u.sha)

  if (!sha) {
    return null
  }

  return {
    behind_count: typeof u.behind_count === 'number' && Number.isFinite(u.behind_count) ? u.behind_count : 0,
    sha,
    subject: text(u.subject) ?? ''
  }
}

/** Coerce an untrusted renderer payload. Null means refuse to act. */
export function normalizeJumpRequest(payload: unknown): JumpRequest | null {
  if (!payload || typeof payload !== 'object') {
    return null
  }

  const raw = payload as { action?: unknown; to?: unknown }

  switch (raw.action) {
    case 'status':

    case 'switch':

    case 'back':
      return { action: raw.action }

    case 'prepare':
      if (raw.to === undefined) {
        return { action: 'prepare' }
      }

      return typeof raw.to === 'string' && SHA_PATTERN.test(raw.to) ? { action: 'prepare', to: raw.to } : null

    default:
      return null
  }
}

function refusal(log: string): null | string {
  return REFUSED_PATTERN.exec(log)?.[1] ?? null
}

function tail(log: string): string {
  const trimmed = log.trim()

  return trimmed.length > LOG_TAIL_CHARS ? trimmed.slice(-LOG_TAIL_CHARS) : trimmed
}

export function createJumpDoor(deps: JumpDeps): (request: JumpRequest) => Promise<JumpResult> {
  const paths = jumpPaths(deps.hermesHome, deps.isWindows)
  const sleep = deps.sleepMs ?? ((ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms)))
  // One launch at a time from this window: a double click must not start two helpers.
  let launching = false

  function invocation(args: string[]): Invocation | null {
    if (!deps.isWindows) {
      return { args, command: paths.helper, verbatim: false }
    }

    if (CMD_UNSAFE_PATH.test(paths.helper)) {
      return null
    }

    return {
      args: ['/d', '/s', '/c', `""${paths.helper}" ${args.join(' ')}"`],
      command: deps.comSpec ?? 'cmd.exe',
      verbatim: true
    }
  }

  function prepareHelper(): null | string {
    if (!deps.fileExists(paths.launcherSource)) {
      return `The Hermes launcher was not found at ${paths.launcherSource}.`
    }

    try {
      deps.ensureHelper(paths.launcherSource, paths.helper)
    } catch (error) {
      return `Could not stage the update helper under ${paths.jumpDir}: ${error instanceof Error ? error.message : String(error)}`
    }

    return null
  }

  async function status(): Promise<JumpResult> {
    if (!deps.fileExists(paths.stateFile)) {
      return { kind: 'no-slots' }
    }

    const failure = prepareHelper()

    if (failure) {
      return { kind: 'error', message: failure }
    }

    const run = invocation(['jump', 'status', '--json'])

    if (!run) {
      return { kind: 'error', message: 'The update helper path contains characters Windows cannot run safely.' }
    }

    const result = await deps.runCapture(run.command, run.args, {
      cwd: paths.jumpDir,
      timeoutMs: STATUS_TIMEOUT_MS,
      windowsHide: true,
      ...(run.verbatim ? { windowsVerbatimArguments: true as const } : {})
    })

    const refused = refusal(result.stderr)

    if (refused) {
      return { kind: 'refused', reason: refused }
    }

    const parsed = result.code === 0 ? parseJumpStatus(result.stdout) : null

    if (!parsed) {
      return {
        kind: 'error',
        message: tail(result.stderr) || 'hermes jump status did not return readable status.'
      }
    }

    return { kind: 'status', status: parsed }
  }

  async function launch(args: string[], logName: string, onAlive: JumpResult): Promise<JumpResult> {
    if (!deps.fileExists(paths.stateFile)) {
      return { kind: 'no-slots' }
    }

    if (launching) {
      return { kind: 'refused', reason: 'An update step is already starting.' }
    }

    const failure = prepareHelper()

    if (failure) {
      return { kind: 'error', message: failure }
    }

    const run = invocation(args)

    if (!run) {
      return { kind: 'error', message: 'The update helper path contains characters Windows cannot run safely.' }
    }

    launching = true

    try {
      const logFile = path.join(paths.jumpDir, logName)
      const fd = deps.openLog(logFile)

      const options: JumpSpawnOptions = {
        cwd: paths.jumpDir,
        detached: true,
        stdio: ['ignore', fd, fd],
        windowsHide: true,
        ...(run.verbatim ? { windowsVerbatimArguments: true as const } : {})
      }

      let child: JumpChild

      try {
        child = deps.spawn(run.command, run.args, options)
      } catch (error) {
        return { kind: 'error', message: error instanceof Error ? error.message : String(error) }
      }

      const early = await new Promise<{ code: null | number } | { error: Error } | null>(resolve => {
        child.once('error', error => resolve({ error }))
        child.once('exit', code => resolve({ code }))
        void sleep(REFUSAL_GRACE_MS).then(() => resolve(null))
      })

      child.unref()

      if (early === null) {
        return onAlive
      }

      if ('error' in early) {
        return { kind: 'error', message: early.error.message }
      }

      const log = deps.readLog(logFile)
      const refused = refusal(log)

      if (early.code === REFUSED_EXIT_CODE || refused) {
        return { kind: 'refused', reason: refused ?? (tail(log) || 'Refused.') }
      }

      if (early.code !== 0) {
        return { kind: 'error', message: tail(log) || `The update helper exited with code ${early.code}.` }
      }

      return onAlive
    } finally {
      launching = false
    }
  }

  return async request => {
    switch (request.action) {
      case 'status':
        return status()

      case 'prepare':
        return launch(
          ['jump', 'prepare', ...(request.to ? ['--to', request.to] : []), '--apply'],
          'prepare.log',
          { kind: 'started' }
        )

      case 'switch':
      case 'back': {
        const running = deps.activeChatCount()

        if (running > 0) {
          return {
            kind: 'refused',
            reason: running === 1 ? '1 chat is still working. Let it finish, then switch.' : `${running} chats are still working. Let them finish, then switch.`
          }
        }

        const result = await launch(
          ['jump', request.action, '--apply', '--relaunch-desktop'],
          `${request.action}.log`,
          { kind: 'switching' }
        )

        // The helper waits for this process to exit, then switches and reopens Desktop on the new slot.
        if (result.kind === 'switching') {
          deps.quit()
        }

        return result
      }
    }
  }
}

// The Desktop door for Hyperdrive Jump (`hermes jump`). Desktop never edits a slot: it reads status,
// starts `prepare`, and hands `switch` / `back` to a hidden helper that outlives this process.
// Every side effect sits behind `JumpDeps`, so vitest drives the real decisions with fakes.

import path from 'node:path'

import type {
  JumpHistoryKind,
  JumpHistoryOutcome,
  JumpLastResult,
  JumpRequest,
  JumpResult,
  JumpSlot,
  JumpSlotName,
  JumpStatus
} from './hyperdrive-jump-types'

const SLOT_NAMES: readonly JumpSlotName[] = ['A', 'B']
// A hex sha only: the value is placed on a cmd.exe command line.
const SHA_PATTERN = /^[0-9a-f]{7,64}$/i
// cmd.exe re-parses its command line, so a path with any of these would change the command.
const CMD_UNSAFE_PATH = /["%&|<>^\r\n]/
// While the helper runs, a REFUSED line counts only once its newline is written (a cut-off reason is not shown);
// once the helper has exited the log is complete, so a last line without a newline counts too.
const REFUSED_LINE = /^REFUSED:[ \t]*(.+?)[ \t]*\r?\n/m
const REFUSED_FINAL = /^REFUSED:[ \t]*(.+?)[ \t]*$/m
const CHAT_STARTED = 'A chat started; switch cancelled'
const REFUSED_EXIT_CODE = 2
const STATUS_TIMEOUT_MS = 15_000
// --fetch asks git for upstream first, which can take a while on a slow link.
const STATUS_FETCH_TIMEOUT_MS = 60_000
const ACCEPTED_PATTERN = /^ACCEPTED\s*$/m
const HANDSHAKE_POLL_MS = 250
// The CLI answers ACCEPTED or REFUSED once its prechecks finish (quiet window, board check); a helper that
// says neither in this long is stuck.
const HANDSHAKE_TIMEOUT_MS = 120_000
const LOG_TAIL_CHARS = 600

export interface JumpPaths {
  jumpDir: string
  /** The published launcher the door tries first, run in place: it names absolute paths, so it needs no copy and no slot. */
  launcher: string
  /** Every launcher a home may publish, in the order the door tries them: a fresh home ships ``bin\hermes.exe``;
   *  a home converted from the older layout may only have ``bin\hermes.cmd`` (and that one can name a tool
   *  folder an upgrade has since removed). */
  launchers: string[]
  slotsDir: string
  stateFile: string
}

export function jumpPaths(hermesHome: string, isWindows: boolean): JumpPaths {
  const slotsDir = path.join(hermesHome, 'slots')
  const jumpDir = path.join(slotsDir, '.jump')
  const bin = path.join(hermesHome, 'bin')
  const launchers = isWindows ? [path.join(bin, 'hermes.exe'), path.join(bin, 'hermes.cmd')] : [path.join(bin, 'hermes')]

  return {
    jumpDir,
    launcher: launchers[0],
    launchers,
    slotsDir,
    stateFile: path.join(slotsDir, 'state.json')
  }
}

/** The part of a spawned child the door needs. `child_process.ChildProcess` satisfies it. */
export interface JumpChild {
  pid?: number
  once(event: 'error', listener: (error: Error) => void): unknown
  once(event: 'exit', listener: (code: null | number) => void): unknown
  unref(): void
}

export interface JumpSpawnOptions {
  cwd: string
  /** Off Windows only: a process group to kill. On Windows `detached` is DETACHED_PROCESS, see `spawnHelper`. */
  detached?: true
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
  fileExists: (file: string) => boolean
  hermesHome: string
  isWindows: boolean
  /** Open a fresh log file for a launch's stdout and stderr (creating its folder); returns its descriptor. */
  openLog: (file: string) => number
  /** The Electron main pid, handed to the CLI so it waits for exactly this process to exit. */
  desktopPid: number
  /** Kill a helper and everything it started. Resolves true when it is stopped (or already gone), false when the kill failed. */
  killTree: (child: JumpChild) => Promise<boolean>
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

  if (value.schema !== 1 || !SLOT_NAMES.includes(value.active as JumpSlotName) || !slotsRaw || typeof slotsRaw !== 'object') {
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
    last_failure: text(value.last_failure),
    restart_pending: value.restart_pending === true,
    schema: 1,
    slots,
    step: text(value.step),
    upstream: normalizeUpstream(value.upstream)
  }
}

const text = (v: unknown): null | string => (typeof v === 'string' && v ? v : null)

function normalizeSlot(slot: Record<string, unknown>): JumpSlot {
  return {
    checks_ok: slot.checks_ok === true,
    last_ran_sha: text(slot.last_ran_sha),
    prepared: slot.prepared === true,
    prepared_at: text(slot.prepared_at),
    sha: text(slot.sha),
    subject: text(slot.subject)
  }
}

const HISTORY_KINDS: readonly JumpHistoryKind[] = ['adopt', 'back', 'switch']
const HISTORY_OUTCOMES: readonly JumpHistoryOutcome[] = ['ok', 'rollback_failed', 'rolled_back']

// An entry outside the contract is dropped rather than guessed at.
function normalizeHistory(entry: unknown): JumpStatus['history'] {
  if (!entry || typeof entry !== 'object') {
    return []
  }

  const e = entry as Record<string, unknown>

  if (!HISTORY_KINDS.includes(e.kind as JumpHistoryKind) || !HISTORY_OUTCOMES.includes(e.outcome as JumpHistoryOutcome)) {
    return []
  }

  return [
    {
      at: text(e.at) ?? '',
      by: text(e.by) ?? '',
      from: text(e.from) ?? '',
      kind: e.kind as JumpHistoryKind,
      outcome: e.outcome as JumpHistoryOutcome,
      to: text(e.to) ?? ''
    }
  ]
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

  const raw = payload as { action?: unknown; fetch?: unknown; to?: unknown }

  switch (raw.action) {
    case 'layout':
      return { action: 'layout' }

    case 'status':
      return raw.fetch === true ? { action: 'status', fetch: true } : { action: 'status' }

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

function refusal(log: string, finished: boolean): null | string {
  return (REFUSED_LINE.exec(log) ?? (finished ? REFUSED_FINAL.exec(log) : null))?.[1] ?? null
}

function stopFailure(child: JumpChild): string {
  return `could not stop the switch helper (pid ${child.pid ?? 'unknown'})`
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
  let prepare: { failure: null | string; running: boolean } = { failure: null, running: false }
  // The last switch/back refusal or failure, held here because the panel may be closed when it happens. The next
  // status read hands it over once.
  let last: JumpLastResult | null = null

  function invocation(args: string[]): Invocation | null {
    const launcher = resolveLauncher()

    if (!launcher) {
      return null
    }

    if (!deps.isWindows) {
      return { args, command: launcher, verbatim: false }
    }

    if (CMD_UNSAFE_PATH.test(launcher)) {
      return null
    }

    return {
      args: ['/d', '/s', '/c', `""${launcher}" ${args.join(' ')}"`],
      command: deps.comSpec ?? 'cmd.exe',
      verbatim: true
    }
  }

  /** The home's published launcher: ``bin\hermes.exe`` on a fresh install, else an older ``bin\hermes.cmd``. */
  function resolveLauncher(): null | string {
    return paths.launchers.find(candidate => deps.fileExists(candidate)) ?? null
  }

  function launcherMissing(): null | string {
    return resolveLauncher() ? null : `The Hermes launcher was not found at ${paths.launchers.join(' or ')}.`
  }

  async function status(fetch: boolean): Promise<JumpResult> {
    if (!deps.fileExists(paths.stateFile)) {
      return { kind: 'no-slots' }
    }

    const failure = launcherMissing()

    if (failure) {
      return { kind: 'error', message: failure }
    }

    const run = invocation(['jump', 'status', '--json', ...(fetch ? ['--fetch'] : [])])

    if (!run) {
      return { kind: 'error', message: 'The update helper path contains characters Windows cannot run safely.' }
    }

    const result = await deps.runCapture(run.command, run.args, {
      cwd: deps.hermesHome,
      timeoutMs: fetch ? STATUS_FETCH_TIMEOUT_MS : STATUS_TIMEOUT_MS,
      windowsHide: true,
      ...(run.verbatim ? { windowsVerbatimArguments: true as const } : {})
    })

    const refused = refusal(result.stderr, true)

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

    const handedOver = last

    last = null

    return { kind: 'status', last: handedOver, prepare, status: parsed }
  }

  interface Launched {
    child: JumpChild
    logFile: string
  }

  function spawnHelper(args: string[], logName: string): { error: JumpResult } | Launched {
    const run = invocation(args)

    if (!run) {
      return { error: { kind: 'error', message: 'The update helper path contains characters Windows cannot run safely.' } }
    }

    const logFile = path.join(paths.jumpDir, logName)
    const fd = deps.openLog(logFile)

    const options: JumpSpawnOptions = {
      cwd: deps.hermesHome,
      stdio: ['ignore', fd, fd],
      windowsHide: true,
      // Never `detached` on Windows: libuv maps it to DETACHED_PROCESS, so the console programs cmd.exe starts
      // open a new visible console (or die at console init). A plain child is enough to outlive Electron: libuv's
      // job has SILENT_BREAKAWAY_OK, so only cmd.exe is killed with us, not the helper it started. See
      // hyperdrive-jump-spawn.test.ts and updater-process.ts (wrapHandoffForDetachedConsole).
      ...(deps.isWindows ? {} : { detached: true as const }),
      ...(run.verbatim ? { windowsVerbatimArguments: true as const } : {})
    }

    try {
      return { child: deps.spawn(run.command, run.args, options), logFile }
    } catch (error) {
      return { error: { kind: 'error', message: error instanceof Error ? error.message : String(error) } }
    }
  }

  function precheck(): JumpResult | null {
    if (!deps.fileExists(paths.stateFile)) {
      return { kind: 'no-slots' }
    }

    const failure = launcherMissing()

    return failure ? { kind: 'error', message: failure } : null
  }

  // prepare is long-running and has no handshake: the door reports what it can see (is the helper alive, how
  // did it end) and the panel polls status for the rest.
  function startPrepare(args: string[]): JumpResult {
    const blocked = precheck()

    if (blocked) {
      return blocked
    }

    if (prepare.running) {
      return { kind: 'refused', reason: 'An update is already being prepared.' }
    }

    const launched = spawnHelper(args, 'prepare.log')

    if ('error' in launched) {
      return launched.error
    }

    prepare = { failure: null, running: true }

    launched.child.once('error', error => {
      prepare = { failure: error.message, running: false }
    })
    launched.child.once('exit', code => {
      const log = deps.readLog(launched.logFile)
      const refused = refusal(log, true)

      prepare = {
        failure: code === 0 ? null : (refused ?? (tail(log) || `The update helper exited with code ${code}.`)),
        running: false
      }
    })
    launched.child.unref()

    return { kind: 'started' }
  }

  // switch / back: the CLI prints ACCEPTED once every precheck passed, or REFUSED: <reason> (exit 2) before
  // that. Desktop quits only on ACCEPTED; there is no guess from elapsed time.
  async function startSwitch(action: 'back' | 'switch'): Promise<JumpResult> {
    const running = deps.activeChatCount()

    if (running > 0) {
      return {
        kind: 'refused',
        reason:
          running === 1
            ? '1 chat is still working. Let it finish, then switch.'
            : `${running} chats are still working. Let them finish, then switch.`
      }
    }

    const blocked = precheck()

    if (blocked) {
      return blocked
    }

    if (launching) {
      return { kind: 'refused', reason: 'An update step is already starting.' }
    }

    launching = true

    try {
      const launched = spawnHelper(
        ['jump', action, '--apply', '--relaunch-desktop', '--desktop-pid', String(deps.desktopPid)],
        `${action}.log`
      )

      if ('error' in launched) {
        return launched.error
      }

      const { child, logFile } = launched
      let exit: { code: null | number } | { error: Error } | null = null

      child.once('error', error => {
        exit = { error }
      })
      child.once('exit', code => {
        exit = { code }
      })

      for (let waited = 0; ; waited += HANDSHAKE_POLL_MS) {
        const log = deps.readLog(logFile)
        const ended = exit as { code: null | number } | { error: Error } | null
        const refused = refusal(log, ended !== null)

        if (refused) {
          return { kind: 'refused', reason: refused }
        }

        if (ACCEPTED_PATTERN.test(log)) {
          // A chat can start while the helper was deciding. Quitting now would kill its turn with no prompt
          // (the handoff quit skips the active-work hold), so look again and cancel the switch instead.
          if (deps.activeChatCount() > 0) {
            const stopped = await deps.killTree(child)

            return stopped
              ? { kind: 'refused', reason: CHAT_STARTED }
              : { kind: 'error', message: `${CHAT_STARTED}, but ${stopFailure(child)}.` }
          }

          child.unref()
          deps.quit()

          return { kind: 'switching' }
        }

        if (ended) {
          if ('error' in ended) {
            return { kind: 'error', message: ended.error.message }
          }

          if (ended.code === REFUSED_EXIT_CODE) {
            return { kind: 'refused', reason: tail(log) || 'Refused.' }
          }

          return { kind: 'error', message: tail(log) || `The update helper exited with code ${ended.code}.` }
        }

        if (waited >= HANDSHAKE_TIMEOUT_MS) {
          const stopped = await deps.killTree(child)
          const stopNote = stopped ? '' : ` Also ${stopFailure(child)}.`

          return { kind: 'error', message: `The switch did not start.${stopNote} ${tail(log)}`.trim() }
        }

        await sleep(HANDSHAKE_POLL_MS)
      }
    } finally {
      launching = false
    }
  }

  return async request => {
    switch (request.action) {
      case 'status':
        return status(request.fetch === true)

      case 'prepare':
        return startPrepare(['jump', 'prepare', ...(request.to ? ['--to', request.to] : []), '--apply'])

      case 'layout':
        return { kind: 'layout', slotted: deps.fileExists(paths.stateFile) }

      case 'switch':
      case 'back': {
        const result = await startSwitch(request.action)

        last =
          result.kind === 'refused'
            ? { kind: 'refused', message: result.reason }
            : result.kind === 'error'
              ? { kind: 'error', message: result.message }
              : null

        return result
      }
    }
  }
}

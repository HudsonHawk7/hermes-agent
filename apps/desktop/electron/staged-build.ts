import fs from 'node:fs'
import path from 'node:path'

export const STAGED_DIR_NAME = 'staged-build'
export const RELAUNCH_FILE_NAME = '.staged-relaunch.json'
export const STAMP_FILE_NAME = 'install-stamp.json'

export interface InstallStamp {
  commit?: string
  builtAt?: string
  version?: string
  updateMechanism?: string
}

export interface StagedUpdateStatus {
  ready: boolean
  updated: boolean
  sessionId: string | null
  profile: string | null
  stagedCommit: string | null
  error?: string
}

export interface RelaunchNote {
  updated?: boolean
  profile?: string | null
  sessionId?: string | null
}

const EMPTY: StagedUpdateStatus = {
  ready: false,
  updated: false,
  sessionId: null,
  profile: null,
  stagedCommit: null
}

function readJson(file: string): Record<string, unknown> | null {
  try {
    const parsed = JSON.parse(fs.readFileSync(file, 'utf8')) as unknown
    return parsed && typeof parsed === 'object' ? parsed as Record<string, unknown> : null
  } catch {
    return null
  }
}

export function readStamp(file: string): InstallStamp | null {
  const parsed = readJson(file)
  if (!parsed) return null
  return {
    commit: typeof parsed.commit === 'string' ? parsed.commit : undefined,
    builtAt: typeof parsed.builtAt === 'string' ? parsed.builtAt : undefined,
    version: typeof parsed.version === 'string' ? parsed.version : undefined,
    updateMechanism: typeof parsed.updateMechanism === 'string' ? parsed.updateMechanism : undefined
  }
}

function realCommit(stamp: InstallStamp | null | undefined): string | null {
  const commit = stamp?.commit?.trim()
  if (!commit || commit === 'unknown' || commit.startsWith('fallback:')) return null
  return commit
}

/**
 * A staged pack is ready when its stamp is a real commit the running app has
 * not already loaded. A missing running stamp still counts: the stage is
 * waiting, and nothing restarts until the button.
 */
export function isNewerStagedStamp(running: InstallStamp | null, staged: InstallStamp | null): boolean {
  const stagedCommit = realCommit(staged)
  if (!stagedCommit) return false
  const runningCommit = realCommit(running)
  if (!runningCommit) return true
  if (staged?.builtAt && running?.builtAt) {
    return staged.builtAt > running.builtAt
  }
  return stagedCommit !== runningCommit
}

export function desktopDirFromResources(resourcesPath: string): string | null {
  let dir = path.resolve(resourcesPath)
  for (let i = 0; i < 8; i++) {
    if (path.basename(dir) === 'release') return path.dirname(dir)
    const parent = path.dirname(dir)
    if (parent === dir) return null
    dir = parent
  }
  return null
}

export function desktopDirFromAppPath(appPath: string): string | null {
  const resolved = path.resolve(appPath)
  if (path.basename(resolved) === 'desktop' && path.basename(path.dirname(resolved)) === 'apps') {
    return resolved
  }
  return desktopDirFromResources(resolved)
}

export function resolveDesktopDir(resourcesPath: string, appPath: string): string | null {
  return desktopDirFromResources(resourcesPath) ?? desktopDirFromAppPath(appPath)
}

export function repoRootFromDesktopDir(desktopDir: string): string | null {
  const root = path.resolve(desktopDir, '..', '..')
  if (fs.existsSync(path.join(root, 'hermes_cli', 'desktop_stage.py'))) return root
  return null
}

export function resolveHelperPython(repoRoot: string, env: NodeJS.ProcessEnv = process.env): string | null {
  const fromEnv = env.HERMES_PYTHON
  if (fromEnv && fs.existsSync(fromEnv)) return fromEnv
  const names = process.platform === 'win32'
    ? ['.venv/Scripts/python.exe', 'venv/Scripts/python.exe']
    : ['.venv/bin/python', 'venv/bin/python']
  for (const rel of names) {
    const candidate = path.join(repoRoot, rel)
    if (fs.existsSync(candidate)) return candidate
  }
  return null
}

export function readStagedUpdateStatus(desktopDir: string | null, running: InstallStamp | null): StagedUpdateStatus {
  if (!desktopDir) return EMPTY
  const staged = readStamp(path.join(desktopDir, STAGED_DIR_NAME, STAMP_FILE_NAME))
  const note = readJson(path.join(desktopDir, RELAUNCH_FILE_NAME))
  return {
    ready: isNewerStagedStamp(running, staged),
    updated: note?.updated === true,
    sessionId: typeof note?.sessionId === 'string' ? note.sessionId : null,
    profile: typeof note?.profile === 'string' ? note.profile : null,
    stagedCommit: realCommit(staged)
  }
}

export interface RestartPlan {
  ok: true
  command: string
  args: string[]
  cwd: string
}

export interface HelperLaunch {
  command: string
  args: string[]
  /** False on Windows: a detached python.exe has no console and dies at startup. */
  detached: boolean
}

const STAGED_EXE_NAMES = ['Hermes.exe', 'hermes.exe', 'Hermes', 'hermes']

/** True when the stage has a packed executable to swap in. A stamp alone is not enough to close the window. */
export function stagedExeExists(desktopDir: string): boolean {
  const root = path.join(desktopDir, STAGED_DIR_NAME)
  if (!fs.existsSync(root)) return false
  const hasExe = (dir: string) => STAGED_EXE_NAMES.some(name => fs.existsSync(path.join(dir, name)))
  if (hasExe(root)) return true
  try {
    return fs.readdirSync(root).some((child: string) => hasExe(path.join(root, child)))
  } catch {
    return false
  }
}

export function planStagedRestart(input: {
  python: string | null
  repoRoot: string | null
  desktopDir: string | null
  pid: number
  profile: string | null
  sessionId: string | null
}): RestartPlan | { ok: false; error: string } {
  if (!input.python) return { ok: false, error: 'python not found' }
  if (!input.repoRoot) return { ok: false, error: 'repo root not found' }
  if (!input.desktopDir) return { ok: false, error: 'desktop dir not found' }
  const args = [
    '-m', 'hermes_cli.desktop_stage', 'apply',
    '--desktop-dir', input.desktopDir,
    '--wait-pid', String(input.pid)
  ]
  if (input.profile) args.push('--profile', input.profile)
  if (input.sessionId) args.push('--session-id', input.sessionId)
  return { ok: true, command: input.python, args, cwd: input.repoRoot }
}

/**
 * How to start the apply helper so it outlives this process.
 *
 * On Windows, `detached: true` is DETACHED_PROCESS. python.exe is a console
 * program and dies during console init with no console, and a child that does
 * not break away dies with Electron's job when we quit. `cmd /c start "" /b`
 * runs python as a grandchild: it keeps the wrapper's hidden console and
 * leaves the job. POSIX can detach directly.
 */
export function stageHelperLaunch(plan: RestartPlan, platform: string): HelperLaunch {
  if (platform === 'win32') {
    return {
      command: 'cmd.exe',
      args: ['/d', '/s', '/c', 'start', '', '/b', plan.command, ...plan.args],
      detached: false
    }
  }

  return { command: plan.command, args: plan.args, detached: true }
}

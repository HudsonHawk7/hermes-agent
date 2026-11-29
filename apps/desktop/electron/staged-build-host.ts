import type { ChildProcess, SpawnOptions } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'

import {
  RELAUNCH_FILE_NAME,
  STAMP_FILE_NAME,
  planStagedRestart,
  stageHelperLaunch,
  readStamp,
  readStagedUpdateStatus,
  repoRootFromDesktopDir,
  resolveDesktopDir,
  resolveHelperPython,
  stagedExeExists
} from './staged-build'

export interface StagedRestartPayload {
  profile?: string | null
  sessionId?: string | null
}

interface IpcEvent {
  // The renderer event is unused. The host quits this process itself.
}

interface IpcLike {
  handle(channel: string, listener: (event: IpcEvent, payload?: StagedRestartPayload) => unknown): void
}

export interface StagedBuildHostDeps {
  resourcesPath: string
  appPath: string
  pid: number
  env?: NodeJS.ProcessEnv
  spawn: (command: string, args: string[], options: SpawnOptions) => ChildProcess
  quit: () => void
}

function desktopDir(deps: StagedBuildHostDeps): string | null {
  return resolveDesktopDir(deps.resourcesPath, deps.appPath)
}

/**
 * Status, ack, and the Restart now click. The click spawns the stage helper
 * and then quits this process. It does not kill anything else. If the helper
 * cannot be started, the window stays open.
 */
export function registerStagedBuildIpc(ipc: IpcLike, deps: StagedBuildHostDeps): void {
  ipc.handle('hermes:staged-update:status', () => {
    const dir = desktopDir(deps)
    const running = readStamp(path.join(deps.resourcesPath, STAMP_FILE_NAME))
    return readStagedUpdateStatus(dir, running)
  })

  ipc.handle('hermes:staged-update:ack', () => {
    const dir = desktopDir(deps)
    if (dir) fs.rmSync(path.join(dir, RELAUNCH_FILE_NAME), { force: true })
    return { ok: true }
  })

  ipc.handle('hermes:staged-update:restart', (_event, payload) => {
    const dir = desktopDir(deps)
    if (!dir || !stagedExeExists(dir)) {
      return { ok: false, error: 'No staged build to restart into' }
    }
    const root = dir ? repoRootFromDesktopDir(dir) : null
    const python = root ? (resolveHelperPython(root, deps.env) ?? 'python') : null
    const plan = planStagedRestart({
      python,
      repoRoot: root,
      desktopDir: dir,
      pid: deps.pid,
      profile: payload?.profile ?? null,
      sessionId: payload?.sessionId ?? null
    })
    if (!plan.ok) return plan
    const launch = stageHelperLaunch(plan, process.platform)
    try {
      const child = deps.spawn(launch.command, launch.args, {
        cwd: plan.cwd,
        detached: launch.detached,
        stdio: 'ignore',
        windowsHide: true,
        env: { ...deps.env, PYTHONPATH: plan.cwd }
      })
      child.unref?.()
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : String(err) }
    }
    deps.quit()
    return { ok: true }
  })
}

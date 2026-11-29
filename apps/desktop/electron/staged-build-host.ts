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
  platform?: string
  spawn: (command: string, args: string[], options: SpawnOptions) => ChildProcess
  quit: () => void
}

function desktopDir(deps: StagedBuildHostDeps): string | null {
  return resolveDesktopDir(deps.resourcesPath, deps.appPath)
}

/**
 * On Windows the helper is a grandchild of `cmd /c start /b`. Quit only after
 * that wrapper exits, so Electron's job does not take the helper with it.
 * A wrapper that never reports an exit leaves the window open.
 */
function waitForWrapperExit(child: ChildProcess): Promise<number | null> {
  if (child.exitCode !== null && child.exitCode !== undefined) {
    return Promise.resolve(child.exitCode)
  }
  if (typeof child.once !== 'function') {
    return Promise.reject(new Error('helper wrapper has no exit event; window left open'))
  }
  return new Promise((resolve, reject) => {
    const onExit = (code: number | null) => {
      child.off?.('error', onError)
      resolve(code)
    }
    const onError = (err: Error) => {
      child.off?.('exit', onExit)
      reject(err)
    }
    child.once('exit', onExit)
    child.once('error', onError)
  })
}

/**
 * Status, ack, and the Restart now click. The click starts the stage helper
 * and quits this process only after the Windows wrapper has broken away.
 * It does not kill anything else. If the helper cannot be started, the window stays open.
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

  ipc.handle('hermes:staged-update:restart', async (_event, payload) => {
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
    const launch = stageHelperLaunch(plan, deps.platform ?? process.platform)
    let child: ChildProcess
    try {
      child = deps.spawn(launch.command, launch.args, {
        cwd: plan.cwd,
        detached: launch.detached,
        stdio: 'ignore',
        windowsHide: true,
        env: { ...deps.env, PYTHONPATH: plan.cwd }
      })
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : String(err) }
    }
    child.unref?.()
    if (!launch.detached) {
      try {
        const code = await waitForWrapperExit(child)
        if (code !== 0) {
          return { ok: false, error: `helper wrapper exited ${code}; window left open` }
        }
      } catch (err) {
        return { ok: false, error: err instanceof Error ? err.message : String(err) }
      }
    }
    deps.quit()
    return { ok: true }
  })
}

// The one IPC door for Hyperdrive Jump: `hermes:jump` takes a typed request and answers a typed result.

import { execFile, spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'

import type { IpcMain } from 'electron'

import { createJumpDoor, type JumpDeps, normalizeJumpRequest } from './hyperdrive-jump'
import type { JumpResult } from './hyperdrive-jump-types'

export const JUMP_CHANNEL = 'hermes:jump'

const TASKKILL_NO_SUCH_PROCESS = 128

export function realJumpDeps(hermesHome: string, host: { activeChatCount: () => number; quit: () => void }): JumpDeps {
  return {
    activeChatCount: host.activeChatCount,
    desktopPid: process.pid,
    killTree: child =>
      new Promise(resolve => {
        if (child.pid === undefined) {
          resolve(true)

          return
        }

        if (process.platform === 'win32') {
          execFile('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true }, error => {
            // taskkill exits 128 when there is no such process: the helper is already gone.
            resolve(!error || (typeof error.code === 'number' && error.code === TASKKILL_NO_SUCH_PROCESS))
          })

          return
        }

        try {
          process.kill(-child.pid, 'SIGKILL')
          resolve(true)
        } catch (error) {
          resolve((error as NodeJS.ErrnoException).code === 'ESRCH')
        }
      }),
    comSpec: process.env.ComSpec,
    fileExists: file => fs.existsSync(file),
    hermesHome,
    isWindows: process.platform === 'win32',
    openLog: file => {
      fs.mkdirSync(path.dirname(file), { recursive: true })

      return fs.openSync(file, 'w')
    },
    quit: host.quit,
    readLog: file => {
      try {
        return fs.readFileSync(file, 'utf8')
      } catch {
        return ''
      }
    },
    runCapture: (command, args, options) =>
      new Promise(resolve => {
        execFile(
          command,
          args,
          {
            cwd: options.cwd,
            encoding: 'utf8',
            timeout: options.timeoutMs,
            windowsHide: options.windowsHide,
            windowsVerbatimArguments: options.windowsVerbatimArguments
          },
          (error, stdout, stderr) => {
            const code = error ? (typeof error.code === 'number' ? error.code : null) : 0

            resolve({ code, stderr: String(stderr), stdout: String(stdout) })
          }
        )
      }),
    spawn: (command, args, options) => {
      const child = spawn(command, args, options)

      // The child holds its own copy of the log descriptor now.
      fs.closeSync(options.stdio[1])

      return child
    }
  }
}

export function registerHyperdriveJumpIpc(ipcMain: Pick<IpcMain, 'handle'>, deps: JumpDeps): void {
  const door = createJumpDoor(deps)

  ipcMain.handle(JUMP_CHANNEL, async (_event, payload: unknown): Promise<JumpResult> => {
    const request = normalizeJumpRequest(payload)

    if (!request) {
      return { kind: 'error', message: 'Unknown update request.' }
    }

    return door(request)
  })
}

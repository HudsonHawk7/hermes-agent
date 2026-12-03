// The one IPC door for Hyperdrive Jump: `hermes:jump` takes a typed request and answers a typed result.

import { execFile, spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'

import type { IpcMain } from 'electron'

import { createJumpDoor, type JumpDeps, normalizeJumpRequest } from './hyperdrive-jump'
import type { JumpResult } from './hyperdrive-jump-types'

export const JUMP_CHANNEL = 'hermes:jump'

export function realJumpDeps(hermesHome: string, host: { activeChatCount: () => number; quit: () => void }): JumpDeps {
  return {
    activeChatCount: host.activeChatCount,
    desktopPid: process.pid,
    killTree: child => {
      if (child.pid === undefined) {
        return
      }

      if (process.platform === 'win32') {
        execFile('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true }, () => undefined)

        return
      }

      try {
        process.kill(-child.pid, 'SIGKILL')
      } catch {
        // Already gone.
      }
    },
    comSpec: process.env.ComSpec,
    ensureHelper: (source, dest) => {
      fs.mkdirSync(path.dirname(dest), { recursive: true })

      const wanted = fs.readFileSync(source)

      try {
        if (fs.readFileSync(dest).equals(wanted)) {
          return
        }
      } catch {
        // Missing: copy below.
      }

      fs.writeFileSync(dest, wanted)
    },
    fileExists: file => fs.existsSync(file),
    hermesHome,
    isWindows: process.platform === 'win32',
    openLog: file => fs.openSync(file, 'w'),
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

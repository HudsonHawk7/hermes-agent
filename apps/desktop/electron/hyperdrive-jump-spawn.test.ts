// Windows process behaviour of the Jump door, proven through the REAL door and REAL deps (no fakes for spawn):
// a runner process plays Electron's main process, `<home>\bin\hermes.cmd` is a stand-in for `hermes jump`.
//
// Why the door spawns NON-detached: libuv gives a `detached` child DETACHED_PROCESS, so the console programs
// `cmd.exe` then starts get a brand-new, visible console window even with windowsHide. A non-detached child is
// created in a job object (KILL_ON_JOB_CLOSE + SILENT_BREAKAWAY_OK): when Electron exits cmd.exe is killed, but
// the program cmd.exe started is not in the job and keeps running. Both claims are tested here, not assumed.
//   Precedent in this app: updater-process.ts wrapHandoffForDetachedConsole (a detached powershell exits 0 without running).
//   libuv src/win/process.c (v1.x): uv__job_create (limit flags, "their subprocesses are not"), the
//   UV_PROCESS_DETACHED branch (DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP) and the per-child AssignProcessToJobObject.
//   Microsoft Learn, JOBOBJECT_BASIC_LIMIT_INFORMATION: JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK "Allows any process
//   associated with the job to create child processes that are not associated with the job."

import { type ChildProcess, execFile, spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import { afterEach, describe, expect, it } from 'vitest'

import { newWindows, visibleWindows } from './test-support/visible-windows'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const DESKTOP = path.resolve(HERE, '..')
const RUNNER = path.join(HERE, 'test-support', 'jump-door-runner.ts')
// Classes a console allocation creates (classic conhost, and ConPTY under a terminal).
const CONSOLE_CLASSES = new Set(['ConsoleWindowClass', 'PseudoConsoleWindow'])

const STANDIN = `const fs = require('node:fs')
const path = require('node:path')
console.log('ACCEPTED')
setTimeout(() => {
  fs.writeFileSync(path.join(__dirname, '..', 'survived.txt'), process.argv.slice(2).join(' '))
}, Number(process.env.STANDIN_SLEEP_MS ?? 4000))
`

const dirs: string[] = []
const runners: ChildProcess[] = []

function slottedHome(): string {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'jump-spawn-'))

  dirs.push(home)
  fs.mkdirSync(path.join(home, 'bin'), { recursive: true })
  fs.mkdirSync(path.join(home, 'slots'), { recursive: true })
  fs.writeFileSync(path.join(home, 'slots', 'state.json'), '{}')
  fs.writeFileSync(path.join(home, 'bin', 'standin.cjs'), STANDIN)
  fs.writeFileSync(path.join(home, 'bin', 'hermes.cmd'), `@echo off\r\n"${process.execPath}" "%~dp0standin.cjs" %*\r\n`)

  return home
}

function startRunner(home: string, holdMs: number): { child: ChildProcess; output: () => string } {
  const child = spawn(process.execPath, ['--import', 'tsx', RUNNER, home, String(holdMs)], {
    cwd: DESKTOP,
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true
  })

  let out = ''

  child.stdout?.on('data', chunk => (out += String(chunk)))
  child.stderr?.on('data', chunk => (out += String(chunk)))
  runners.push(child)

  return { child, output: () => out }
}

async function until(check: () => boolean, ms: number, what: string): Promise<void> {
  const deadline = Date.now() + ms

  while (!check()) {
    if (Date.now() > deadline) {
      throw new Error(`timed out waiting for ${what}`)
    }

    await new Promise(resolve => setTimeout(resolve, 100))
  }
}

function killTree(child: ChildProcess): Promise<void> {
  return new Promise(resolve => {
    if (child.pid === undefined || child.exitCode !== null) {
      resolve()

      return
    }

    execFile('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true }, () => resolve())
  })
}

afterEach(async () => {
  await Promise.all(runners.splice(0).map(killTree))

  for (const dir of dirs.splice(0)) {
    fs.rmSync(dir, { force: true, maxRetries: 10, recursive: true, retryDelay: 300 })
  }
})

describe.skipIf(process.platform !== 'win32')('the real door spawn on Windows', () => {
  it('the stand-in jump outlives the process that started it (non-detached, hidden, unref)', async () => {
    const home = slottedHome()
    const marker = path.join(home, 'survived.txt')
    const { child, output } = startRunner(home, 0)

    const exited = new Promise<number | null>(resolve => child.once('exit', resolve))

    expect(await exited, output()).toBe(0)
    expect(output()).toContain('QUIT')
    expect(output()).toContain('"kind":"switching"')
    // The runner is gone and the stand-in has not finished its sleep: it had to survive on its own.
    expect(fs.existsSync(marker), 'the stand-in must still be asleep when the runner exits').toBe(false)

    await until(() => fs.existsSync(marker), 30_000, 'the stand-in to write its marker after the runner exited')

    expect(fs.readFileSync(marker, 'utf8')).toBe(`jump switch --apply --relaunch-desktop --desktop-pid ${child.pid}`)
  })

  it('opens no console window while the helper runs', async () => {
    const home = slottedHome()
    const before = visibleWindows()

    expect(before.length, 'the window enumeration itself must see windows').toBeGreaterThan(0)
    const { output } = startRunner(home, 15_000)

    await until(() => output().includes('QUIT'), 30_000, 'the door to accept')
    // The stand-in is a console program started by cmd.exe: if a console window is going to appear it is up by now.
    await new Promise(resolve => setTimeout(resolve, 2500))

    const opened = newWindows(before, visibleWindows()).filter(w => CONSOLE_CLASSES.has(w.className))

    expect(opened, `new console windows: ${JSON.stringify(opened)}`).toEqual([])
  })
})

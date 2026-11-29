import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

import { afterEach, describe, expect, test } from 'vitest'

import {
  isNewerStagedStamp,
  planStagedRestart,
  readStagedUpdateStatus,
  resolveDesktopDir,
  stageHelperLaunch
} from './staged-build'
import { registerStagedBuildIpc } from './staged-build-host'

function stamp(commit: string, builtAt: string) {
  return { commit, builtAt, version: '1.0.0', updateMechanism: 'manual' }
}

describe('staged build status', () => {
  test('a newer staged stamp is ready and an older one is not', () => {
    const running = stamp('aaa', '2026-11-28T00:00:00.000Z')
    expect(isNewerStagedStamp(running, stamp('bbb', '2026-11-28T01:00:00.000Z'))).toBe(true)
    expect(isNewerStagedStamp(running, stamp('bbb', '2026-11-27T00:00:00.000Z'))).toBe(false)
    expect(isNewerStagedStamp(running, stamp('aaa', '2026-11-28T00:00:00.000Z'))).toBe(false)
    expect(isNewerStagedStamp(null, stamp('bbb', '2026-11-28T01:00:00.000Z'))).toBe(true)
    expect(isNewerStagedStamp(running, null)).toBe(false)
  })

  test('a staged folder next to release is ready, and the running stamp file is not the stage', () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'staged-build-'))
    const desktop = path.join(root, 'apps', 'desktop')
    const resources = path.join(desktop, 'release', 'win-unpacked', 'resources')
    fs.mkdirSync(path.join(desktop, 'staged-build'), { recursive: true })
    fs.mkdirSync(resources, { recursive: true })
    fs.writeFileSync(path.join(resources, 'install-stamp.json'), JSON.stringify(stamp('running', '2026-11-28T00:00:00.000Z')))
    fs.writeFileSync(path.join(desktop, 'staged-build', 'install-stamp.json'), JSON.stringify(stamp('staged', '2026-11-28T02:00:00.000Z')))

    const dir = resolveDesktopDir(resources, path.join(desktop, 'dist'))
    const status = readStagedUpdateStatus(dir, stamp('running', '2026-11-28T00:00:00.000Z'))

    expect(dir).toBe(desktop)
    expect(status.ready).toBe(true)
    expect(status.updated).toBe(false)
    expect(JSON.parse(fs.readFileSync(path.join(resources, 'install-stamp.json'), 'utf8')).commit).toBe('running')
    fs.rmSync(root, { recursive: true, force: true })
  })
})

describe('Restart now plan', () => {
  test('the helper waits for this process and never kills it', () => {
    const plan = planStagedRestart({
      python: 'C:/Python/python.exe',
      repoRoot: 'C:/repo',
      desktopDir: 'C:/repo/apps/desktop',
      pid: 42,
      profile: 'hera',
      sessionId: 'chat-1'
    })
    expect(plan.ok).toBe(true)
    if (!plan.ok) return
    expect(plan.args).toEqual([
      '-m', 'hermes_cli.desktop_stage', 'apply',
      '--desktop-dir', 'C:/repo/apps/desktop',
      '--wait-pid', '42',
      '--profile', 'hera',
      '--session-id', 'chat-1'
    ])
    expect(plan.args.join(' ')).not.toContain('taskkill')
  })

  test('windows starts the helper as a grandchild so it outlives the quit', () => {
    const plan = planStagedRestart({
      python: 'C:/repo/.venv/Scripts/python.exe',
      repoRoot: 'C:/repo',
      desktopDir: 'C:/repo/apps/desktop',
      pid: 42,
      profile: 'hera',
      sessionId: 'chat-1'
    })
    expect(plan.ok).toBe(true)
    if (!plan.ok) return
    const launch = stageHelperLaunch(plan, 'win32')
    expect(launch.detached).toBe(false)
    expect(launch.command).toBe('cmd.exe')
    expect(launch.args.slice(0, 6)).toEqual(['/d', '/s', '/c', 'start', '', '/b'])
    expect(launch.args.join(' ')).toContain('hermes_cli.desktop_stage apply')
    expect(launch.args.join(' ')).not.toContain('taskkill')
    expect(stageHelperLaunch(plan, 'linux').detached).toBe(true)
  })

  test('a missing python does not produce a quit plan', () => {
    expect(planStagedRestart({
      python: null,
      repoRoot: 'C:/repo',
      desktopDir: 'C:/repo/apps/desktop',
      pid: 1,
      profile: null,
      sessionId: null
    })).toEqual({ ok: false, error: 'python not found' })
  })
})

describe('restart IPC', () => {
  const handlers = new Map<string, (event: unknown, payload?: { profile?: string | null; sessionId?: string | null }) => unknown>()
  const ipc = {
    handle(channel: string, listener: (event: unknown, payload?: { profile?: string | null; sessionId?: string | null }) => unknown) {
      handlers.set(channel, listener)
    }
  }

  afterEach(() => handlers.clear())

  test('status is ready and restart is not called until the handler runs', async () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'staged-ipc-'))
    const desktop = path.join(root, 'apps', 'desktop')
    const resources = path.join(desktop, 'release', 'win-unpacked', 'resources')
    fs.mkdirSync(path.join(root, 'hermes_cli'), { recursive: true })
    fs.writeFileSync(path.join(root, 'hermes_cli', 'desktop_stage.py'), '# test\n')
    fs.mkdirSync(path.join(desktop, 'staged-build'), { recursive: true })
    fs.mkdirSync(resources, { recursive: true })
    fs.writeFileSync(path.join(resources, 'install-stamp.json'), JSON.stringify(stamp('running', '2026-11-28T00:00:00.000Z')))
    fs.writeFileSync(path.join(desktop, 'staged-build', 'install-stamp.json'), JSON.stringify(stamp('staged', '2026-11-28T03:00:00.000Z')))
    const spawned: Array<{ command: string; args: string[]; detached?: boolean }> = []
    let quit = 0
    registerStagedBuildIpc(ipc, {
      resourcesPath: resources,
      appPath: path.join(desktop, 'dist'),
      pid: 99,
      env: {},
      spawn: (command, args, options) => {
        spawned.push({ command, args, detached: options.detached })
        return { unref() {}, once(event: string, listener: (code: number | null) => void) { if (event === 'exit') listener(0) }, off() {} } as never
      },
      quit: () => { quit += 1 }
    })

    const status = handlers.get('hermes:staged-update:status')?.({}, undefined) as { ready: boolean }
    expect(status.ready).toBe(true)
    expect(spawned).toEqual([])
    expect(quit).toBe(0)

    const held = await handlers.get('hermes:staged-update:restart')?.({}, { profile: 'hera', sessionId: 'chat-1' }) as { ok: boolean }
    expect(held.ok).toBe(false)
    expect(quit).toBe(0)

    fs.writeFileSync(path.join(desktop, 'staged-build', 'Hermes.exe'), 'exe')
    const result = await handlers.get('hermes:staged-update:restart')?.({}, { profile: 'hera', sessionId: 'chat-1' }) as { ok: boolean }
    expect(result.ok).toBe(true)
    expect(quit).toBe(1)
    const launch = spawned[0]
    const joined = [launch?.command, ...(launch?.args ?? [])].join(' ')
    expect(joined).toContain('-m hermes_cli.desktop_stage apply')
    expect(joined).toContain('--wait-pid')
    expect(joined).toContain('99')
    expect(joined).not.toContain('taskkill')
    if (process.platform === 'win32') {
      expect(launch?.command).toBe('cmd.exe')
      expect(launch?.detached).toBe(false)
      expect(launch?.args.slice(0, 6)).toEqual(['/d', '/s', '/c', 'start', '', '/b'])
    } else {
      expect(launch?.detached).toBe(true)
    }
    fs.rmSync(root, { recursive: true, force: true })
  })

  test('windows does not quit until the start wrapper has exited', async () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'staged-quit-order-'))
    const desktop = path.join(root, 'apps', 'desktop')
    const resources = path.join(desktop, 'release', 'win-unpacked', 'resources')
    fs.mkdirSync(path.join(root, 'hermes_cli'), { recursive: true })
    fs.writeFileSync(path.join(root, 'hermes_cli', 'desktop_stage.py'), '# test\n')
    fs.mkdirSync(path.join(desktop, 'staged-build'), { recursive: true })
    fs.mkdirSync(resources, { recursive: true })
    fs.writeFileSync(path.join(resources, 'install-stamp.json'), JSON.stringify(stamp('running', '2026-11-28T00:00:00.000Z')))
    fs.writeFileSync(path.join(desktop, 'staged-build', 'install-stamp.json'), JSON.stringify(stamp('staged', '2026-11-28T03:00:00.000Z')))
    fs.writeFileSync(path.join(desktop, 'staged-build', 'Hermes.exe'), 'exe')

    let exitListener: ((code: number | null) => void) | null = null
    let quit = 0
    const order: string[] = []
    registerStagedBuildIpc(ipc, {
      resourcesPath: resources,
      appPath: path.join(desktop, 'dist'),
      pid: 99,
      env: {},
      platform: 'win32',
      spawn: () => {
        order.push('spawn')
        return {
          unref() {},
          exitCode: null,
          once(event: string, listener: (code: number | null) => void) {
            if (event === 'exit') exitListener = listener
          },
          off() {}
        } as never
      },
      quit: () => {
        order.push('quit')
        quit += 1
      }
    })

    const pending = handlers.get('hermes:staged-update:restart')?.({}, { profile: 'hera', sessionId: 'chat-1' })
    expect(quit).toBe(0)
    expect(order).toEqual(['spawn'])
    expect(exitListener).toBeTypeOf('function')
    exitListener?.(0)
    const result = await pending as { ok: boolean }
    expect(result.ok).toBe(true)
    expect(quit).toBe(1)
    expect(order).toEqual(['spawn', 'quit'])
    fs.rmSync(root, { recursive: true, force: true })
  })
})

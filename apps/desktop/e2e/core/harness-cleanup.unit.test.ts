/**
 * cleanup() auto-keeps a sandbox only when Desktop was attempted and never reached ready.
 * Specs that never write desktop.log must still delete the home on a successful pass.
 */
import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'

import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { createCoreSandbox, sandboxBootReady } from './harness'

const keptEnv = process.env.HERMES_E2E_CORE_KEEP
const keptRoot = process.env.HERMES_E2E_CORE_ROOT

beforeEach(() => {
  delete process.env.HERMES_E2E_CORE_KEEP
  process.env.HERMES_E2E_CORE_ROOT = fs.mkdtempSync(path.join(os.tmpdir(), 'hermes-cleanup-unit-'))
})

afterEach(() => {
  if (keptEnv === undefined) {
    delete process.env.HERMES_E2E_CORE_KEEP
  } else {
    process.env.HERMES_E2E_CORE_KEEP = keptEnv
  }

  const root = process.env.HERMES_E2E_CORE_ROOT

  if (keptRoot === undefined) {
    delete process.env.HERMES_E2E_CORE_ROOT
  } else {
    process.env.HERMES_E2E_CORE_ROOT = keptRoot
  }

  if (root && fs.existsSync(root)) {
    fs.rmSync(root, { recursive: true, force: true })
  }
})

describe('createCoreSandbox cleanup keep policy', () => {
  it('deletes a sandbox that never wrote desktop.log', () => {
    const sandbox = createCoreSandbox('no-desktop-log')

    expect(sandboxBootReady(sandbox.hermesHome)).toMatchObject({
      ready: false,
      logPresent: false,
      detail: 'no desktop.log written'
    })
    expect(fs.existsSync(sandbox.root)).toBe(true)

    sandbox.cleanup()

    expect(fs.existsSync(sandbox.root)).toBe(false)
  })

  it('deletes a never-booted sandbox even when the caller passes keep:false', () => {
    const sandbox = createCoreSandbox('no-log-keep-false')

    sandbox.cleanup({ keep: false })

    expect(fs.existsSync(sandbox.root)).toBe(false)
  })

  it('keeps a sandbox whose desktop.log has no ready line', () => {
    const sandbox = createCoreSandbox('failed-boot-log')
    const logs = path.join(sandbox.hermesHome, 'logs')

    fs.mkdirSync(logs, { recursive: true })
    fs.writeFileSync(
      path.join(logs, 'desktop.log'),
      '2026-11-29 10:00:00,000 [boot] Resolving Hermes runtime\n'
        + '2026-11-29 10:01:10,000 [boot] Desktop boot failed: Gateway starting (deadline)\n',
      'utf8'
    )

    expect(sandboxBootReady(sandbox.hermesHome)).toMatchObject({
      ready: false,
      logPresent: true
    })

    sandbox.cleanup({ keep: false })

    expect(fs.existsSync(sandbox.root)).toBe(true)
    expect(fs.existsSync(path.join(sandbox.root, 'BOOT-FAILED.txt'))).toBe(true)

    // Leave no debris under the unit root after the assertion.
    fs.rmSync(sandbox.root, { recursive: true, force: true })
  })

  it('deletes a sandbox whose desktop.log reached ready', () => {
    const sandbox = createCoreSandbox('ready-boot-log')
    const logs = path.join(sandbox.hermesHome, 'logs')

    fs.mkdirSync(logs, { recursive: true })
    fs.writeFileSync(
      path.join(logs, 'desktop.log'),
      '2026-11-29 10:00:00,000 [boot] Resolving Hermes runtime\n'
        + '2026-11-29 10:00:13,700 [boot] Hermes gateway is ready\n',
      'utf8'
    )

    expect(sandboxBootReady(sandbox.hermesHome)).toMatchObject({
      ready: true,
      logPresent: true,
      detail: null
    })

    sandbox.cleanup({ keep: false })

    expect(fs.existsSync(sandbox.root)).toBe(false)
  })
})

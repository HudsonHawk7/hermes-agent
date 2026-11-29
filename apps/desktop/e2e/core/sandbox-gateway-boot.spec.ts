/**
 * A sandbox Desktop boots its OWN gateway while the GM's live one is already up.
 *
 * The call-demo proof (share screen, share mic) needs a hidden Desktop on a throwaway
 * HERMES_HOME, and that Desktop has to start and reach a ready gateway on this same box.
 * It failed with `Gateway starting (deadline)` after ~70 s while the live gateway held
 * :8642 and the machine lock. `DEFAULT_ENSURE_TIMEOUT` (60 s) is the product default and
 * stays a minute; a core sandbox is colder than a plain cold boot, so the harness names
 * its own deadline (HERMES_GATEWAY_ENSURE_TIMEOUT, see coreAppEnv) and keeps the sandbox
 * home plus the gateway's own logs when a boot still dies.
 *
 * What this asserts, in the order the failure showed up:
 *  1. the live gateway answers /health before the sandbox boots (the premise);
 *  2. the Desktop main process carries the named deadline the harness set;
 *  3. the sandbox boot reaches "Hermes gateway is ready" and names no boot failure;
 *  4. exactly one gateway runs for that HERMES_HOME — its own process, port and lock;
 *  5. the live gateway still answers after the sandbox has booted (untouched).
 */

import { expect, test } from '@playwright/test'

import {
  backendProcesses,
  coreAppEnv,
  createCoreSandbox,
  keepGatewayLogs,
  launchCoreApp,
  sandboxBootReady,
  stopSandboxGateway,
  writeProviderHome
} from './harness'
import { startScriptedProvider } from './provider'

/** The GM's live gateway answers on the default API port; another box may have none up. */
const LIVE_HEALTH = 'http://127.0.0.1:8642/health'

async function liveGatewayAnswers(): Promise<boolean> {
  try {
    const response = await fetch(LIVE_HEALTH, { signal: AbortSignal.timeout(2_000) })

    return response.ok
  } catch {
    return false
  }
}

test('a sandbox Desktop boots its own gateway beside the live one and reaches ready', async () => {
  test.setTimeout(15 * 60_000)

  const liveBefore = await liveGatewayAnswers()
  const provider = await startScriptedProvider()
  const sandbox = createCoreSandbox('gateway-boot')
  writeProviderHome(sandbox.hermesHome, provider.url)
  let app: Awaited<ReturnType<typeof launchCoreApp>> | null = null
  let ready = false

  try {
    const started = Date.now()

    app = await launchCoreApp(coreAppEnv(sandbox))

    // The harness owns this sandbox, so it names the deadline the client waits for; the product
    // default stays 60 s. If this reads undefined the sandbox is back on the plain default.
    const namedDeadline = await app.app.evaluate(() => process.env.HERMES_GATEWAY_ENSURE_TIMEOUT)

    expect(namedDeadline, 'coreAppEnv names a sandbox deadline').toBe('180')

    await expect
      .poll(() => sandboxBootReady(sandbox.hermesHome), { timeout: 180_000, message: 'sandbox boot verdict' })
      .toMatchObject({ ready: true, detail: null })

    const boot = sandboxBootReady(sandbox.hermesHome)
    const launchMs = Date.now() - started

    ready = true
    // eslint-disable-next-line no-console
    console.log(
      `[e2e] sandbox gateway ready ${boot.elapsedMs === null ? '?' : (boot.elapsedMs / 1000).toFixed(1)} s after runtime resolve `
      + `(${(launchMs / 1000).toFixed(1)} s after launch, live gateway up before: ${liveBefore})`
    )

    // Its own process: a sandbox that dialled the live gateway would show no daemon under this
    // HERMES_HOME, and the live pid would appear here instead.
    const gateways = backendProcesses(sandbox)

    expect(gateways.map(entry => `${entry.pid} ${entry.cmdline.slice(0, 160)}`), 'one sandbox gateway').toHaveLength(1)
    expect(gateways[0]!.pid, 'a live gateway process for this HERMES_HOME').toBeGreaterThan(0)

    if (liveBefore) {
      await expect
        .poll(() => liveGatewayAnswers(), { timeout: 30_000, message: 'the live gateway still answers /health' })
        .toBe(true)
    }
  } finally {
    if (app) {
      await app.app.close().catch(() => undefined)
    }

    const logs = keepGatewayLogs(sandbox.root, sandbox.hermesHome)

    // eslint-disable-next-line no-console
    console.log(`[e2e] sandbox gateway logs: ${logs ?? '(none)'}`)

    if (backendProcesses(sandbox).length > 0) {
      const stopped = stopSandboxGateway(sandbox, { interrupt: true })

      // eslint-disable-next-line no-console
      console.log(`[e2e] sandbox gateway stop exit ${stopped.code}: ${stopped.output.trim()}`)
    }

    await provider.close()
    sandbox.cleanup({ keep: !ready })
  }
})

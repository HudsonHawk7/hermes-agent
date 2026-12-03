/**
 * Bots: a line typed right after a roster click reaches the bot that was
 * clicked.
 *
 * The GM clicked a bot in the roster and started typing in the same breath.
 * The click is not instant: the bot's Bot Chat has to be minted on HER
 * backend (which may have to be spawned first) before the window can bind to
 * it. A send inside that gap used to leave as an ordinary new chat on the
 * AMBIENT backend — the previous bot — while the pane was already showing her
 * name (12/2 02:12-02:42, five runs on a loaded box: the typed turn landed in
 * the primary profile as `agent:main`, and her own kickoff turn arrived 1.3 s
 * later).
 *
 * So this spec does what a person does, in the order a person does it: click
 * the row, then type and send at once, with no wait for the chat to bind. The
 * turn must be stored in the clicked bot's profile and nowhere else — whether
 * the Desktop achieved that by holding the send until the chat was bound or by
 * pinning the send to the pending owner route is the implementation's call.
 *
 * Only the LLM is faked (a scripted provider); the app, the gateways and the
 * state.db files are real. Two local profiles on the same `HERMES_HOME`, one
 * of them never dialed before the click, is what makes the mint window real.
 */

import { spawn } from 'node:child_process'
import * as fs from 'node:fs'
import * as path from 'node:path'

import { expect, type Page, test } from '@playwright/test'

import {
  coreAppEnv,
  createCoreSandbox,
  currentSessionId,
  launchCoreApp,
  recordWebSockets,
  send,
  storedSessionForMarker,
  waitForInteractive,
  writeProviderHome
} from './harness'
import { startScriptedProvider } from './provider'

// The fixture bot. Its profile directory name is the fixture's, not a product
// name: the roster key (`local/<profile>`) and the humanized label both come
// from it, and nothing in the app knows it in advance.
const COMPANION = 'companion'
const COMPANION_LABEL = 'Companion Fixture'

const nonce = Math.random()
  .toString(36)
  .slice(2, 8)
  .replace(/[^a-z0-9]/g, 'x')
  .padEnd(4, 'q')

const U = (n: number) => `U${n}-${nonce}`

/** How long a load unit is allowed to live, hard, no matter what happens to
 *  this test process. A race proof wants the box busy while the click lands,
 *  and nothing more: a burner that outlives its own spec pins the machine that
 *  runs the GM's live Desktop (16:26 CT, 12/2 — four of them held four cores
 *  for 45 minutes after their playwright run had already exited). So each unit
 *  is bounded twice over: the test kills it in `finally`, and the unit exits on
 *  its own clock even if the test process is killed outright. */
const LOAD_UNIT_MS = 120_000

/** Start `units` CPU pressure units for this test only. Returns the stopper.
 *  Off unless `HERMES_E2E_LOAD` asks for it (`HERMES_E2E_LOAD=4`), so a normal
 *  run costs nothing. */
function startCpuLoad(units: number): () => void {
  if (!Number.isFinite(units) || units <= 0) {
    return () => {}
  }

  const unit = [
    `const end = Date.now() + ${LOAD_UNIT_MS};`,
    'const burn = () => {',
    '  if (Date.now() > end) process.exit(0);',
    '  let x = 0;',
    '  for (let i = 0; i < 1e6; i += 1) x += i;',
    '  setImmediate(burn);',
    '};',
    'burn();'
  ].join('\n')

  const children = Array.from({ length: Math.min(units, 16) }, () =>
    spawn(process.execPath, ['-e', unit], { stdio: 'ignore', windowsHide: true })
  )

  const stop = () => {
    for (const child of children) {
      try {
        child.kill('SIGKILL')
      } catch {
        // already gone
      }
    }
  }

  // Belt and braces: if the worker dies without unwinding, still take them out.
  process.once('exit', stop)

  return stop
}

/** Front the Bots pane the way a person does and wait for its roster rows. */
async function openBots(page: Page) {
  const tab = page
    .getByRole('button', { name: 'Bots', exact: true })
    .or(page.getByRole('tab', { name: 'Bots', exact: true }))
    .first()

  await tab.click()
  await expect(page.locator('[data-roster-key]').first()).toBeVisible({ timeout: 60_000 })
}

test('a send typed straight after a roster click reaches the clicked bot', async () => {
  test.setTimeout(600_000)

  const provider = await startScriptedProvider()
  const sandbox = createCoreSandbox('bot-race')

  // Two profiles on one home: the launch profile the window starts on, and the
  // bot the GM clicks. Her backend is COLD at the click — that is the window
  // the bug lives in, and it is what a first open of a bot really does.
  writeProviderHome(sandbox.hermesHome, provider.url)
  writeProviderHome(path.join(sandbox.hermesHome, 'profiles', COMPANION), provider.url)
  fs.writeFileSync(
    path.join(sandbox.hermesHome, 'profiles', COMPANION, 'profile.yaml'),
    `display_name: "${COMPANION_LABEL}"\n`
  )

  const { app, page } = await launchCoreApp(coreAppEnv(sandbox))
  const ws = recordWebSockets(page)

  // Optional CPU pressure, held only for this test (`HERMES_E2E_LOAD=4`). The
  // race is real without it; pressure is what makes it likely, which is how it
  // was found (a parallel vitest run on the GM's box).
  const stopLoad = startCpuLoad(Number(process.env.HERMES_E2E_LOAD ?? '0'))

  try {
    await waitForInteractive(app, page)
    await openBots(page)

    const row = page.locator(`[data-roster-key*="${COMPANION}"]`).first()
    await expect(row, `the roster shows ${COMPANION_LABEL}`).toBeVisible({ timeout: 60_000 })

    // What the window did, in order, for the failure message: the route as it
    // changed, and when. Hash changes are the renderer's own record of which
    // chat it thought it was on, without a poll to skew the timing.
    await page.evaluate(() => {
      const trace: Array<[string, number]> = []

      ;(window as unknown as { __routeTrace: Array<[string, number]> }).__routeTrace = trace
      trace.push([location.hash, Date.now()])
      window.addEventListener('hashchange', () => trace.push([location.hash, Date.now()]))
    })

    const marker = U(1)
    provider.script(marker, [{ text: ['typed reply ', marker] }])

    // THE RACE: click, then send at once. No wait for the pane, no wait for the
    // Call pill, no wait for her chat to exist — a person does not wait.
    await row.click({ timeout: 20_000 })
    await send(page, `${marker} hello from the roster click`, 'Enter', ws)

    // The turn belongs to the bot that was clicked, in her own state.db.
    await expect
      .poll(() => storedSessionForMarker(sandbox, COMPANION, marker), {
        timeout: 180_000,
        message: `${COMPANION_LABEL}'s profile stores the typed turn`
      })
      .not.toBeNull()

    const trace = await page.evaluate(
      () => (window as unknown as { __routeTrace: Array<[string, number]> }).__routeTrace
    )

    const landed = {
      companion: storedSessionForMarker(sandbox, COMPANION, marker),
      launch: storedSessionForMarker(sandbox, 'default', marker),
      routes: trace.map(([hash, at]) => `${at} ${hash}`).slice(-12),
      currentHash: await currentSessionId(page)
    }

    // Not in the launch profile. This is the bug's exact shape: the click's chat
    // was not bound yet, so the send left as a new chat on the ambient backend.
    expect(
      landed.launch,
      `the typed turn is not stored in the launch profile (${JSON.stringify(landed)})`
    ).toBeNull()

    // And the window ends up on her chat, with the turn and its reply rendered.
    await expect
      .poll(() => currentSessionId(page), { timeout: 60_000, message: 'the window is on her chat' })
      .toBe(landed.companion)
    await expect(page.getByText(`typed reply ${marker}`).first()).toBeVisible({ timeout: 120_000 })
  } finally {
    stopLoad()
    await app.close()
    await provider.close()
  }
})

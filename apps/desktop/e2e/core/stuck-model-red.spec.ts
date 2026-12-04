/**
 * C-model core: a model pick must be validated, and a pick must not leak
 * across profiles.
 *
 * The composer's model pill stores its pick in localStorage under a GLOBAL
 * scope in local mode (`hermes.desktop.composer.model` / `.provider` /
 * `.model-source`, src/store/session.ts). Two things follow, and both are
 * broken on this head:
 *
 *  1. Picking a model whose provider is listed but NOT connected is accepted
 *     silently: the draft path in `selectModel` (use-model-controls.ts) paints
 *     the pick and returns `true` without any backend check, so the pill keeps
 *     a model the next `session.create` cannot run. The user gets no refusal
 *     until the turn itself fails.
 *  2. Because the pick is global, it follows the user into another profile:
 *     `startFreshSessionDraft` calls `restoreComposerModelSelection()`, which
 *     re-reads that same global key, so profile B's composer shows (and ships)
 *     profile A's provider/model — not B's own configured model.
 *
 * Fixture: an isolated sandbox HERMES_HOME with the scripted 'mock' provider
 * connected, plus a SECOND provider `ghost` that is listed with an explicit
 * `models:` map but whose `key_env` (GHOST_API_KEY) is absent from .env — the
 * smallest config-only way to make an unconnected provider pickable. A second
 * profile `second` has its own connected mock config. The LLM is the only fake.
 *
 * Readiness note: `waitForInteractive` additionally requires
 * `BrowserWindow.isVisible()`. This Windows lane boots the window with
 * isVisible() === false for the whole run (measured: one window, title Hermes,
 * visible:false, while the renderer paints normally), so that gate never
 * passes here. The gate below is the same user-visible state without it:
 * composer mounted, the boot splash (fixed `data-glass-opaque` overlay) lifted,
 * and the model pill resolved to a model.
 */

import * as fs from 'node:fs'
import * as path from 'node:path'

import { type ElectronApplication, expect, type Page, test } from '@playwright/test'

import {
  composer,
  coreAppEnv,
  createCoreSandbox,
  launchCoreApp,
  providerConfigYaml,
  sandboxProcesses,
  send,
  writeProviderHome
} from './harness'
import { type ScriptedProvider, startScriptedProvider } from './provider'

const nonce = Math.random()
  .toString(36)
  .slice(2, 8)
  .replace(/[^a-z0-9]/g, 'x')
  .padEnd(4, 'q')

// Every scenario boots a real app + its own gateway (~2 min cold on this lane),
// and the profile scenarios pay a backend swap too; the lane's 180 s default
// would cut a red run before its own failure surfaced. Bounded, no retries.
test.setTimeout(600_000)

/** A provider the picker lists (explicit `models:`) with no credential behind it. */
const GHOST_PROVIDER = `  ghost:
    api: http://127.0.0.1:9/v1
    name: Ghost
    api_mode: chat_completions
    key_env: GHOST_API_KEY
    models:
      ghost-model: {}
`

/** Refusal the user must get BEFORE anything is sent: it names the provider. */
const REFUSAL = /Ghost.*(not connected|isn.t logged in|not logged in)/i

/** Full-window boot splash: painted until the profile's gateway answers. */
const BOOT_SPLASH = 'div[data-glass-opaque]'

/** First-run "Hermes got a new look" takeover of the main pane. */
const DISCOVERY_SPLASH = '[data-slot="discovery-splash-layer"]'

const pill = (page: Page) => page.locator('[data-tour="model-pill"]:visible').first()

interface Run {
  app: ElectronApplication
  page: Page
  provider: ScriptedProvider
}

/** The app is usable: composer mounted and the boot splash gone. */
async function waitForAppReady(page: Page): Promise<void> {
  await expect(composer(page), 'the composer mounts').toBeVisible({ timeout: 300_000 })
  await expect(page.locator(BOOT_SPLASH), 'the boot splash lifts once this profile answers').toHaveCount(0, {
    timeout: 300_000
  })

  // First run puts a "Hermes got a new look" discovery splash over the main
  // pane (per profile, so it can greet a switch too). It is not what this spec
  // is about: close it the way the copy tells the user to.
  const discovery = page.locator(DISCOVERY_SPLASH)
  if ((await discovery.count()) > 0) {
    await page.keyboard.press('Escape')
    if ((await discovery.count()) > 0) {
      await page
        .getByRole('button', { name: /get to work/i })
        .click({ timeout: 10_000 })
        .catch(() => undefined)
    }
    await expect(discovery, 'the first-run discovery splash closes').toHaveCount(0, { timeout: 20_000 })
  }
}

/** Wait until the composer's pill is on screen and carries the profile's model. */
async function waitForModelPill(page: Page): Promise<void> {
  await waitForAppReady(page)
  const button = page.locator('[data-tour="model-pill"]:visible').first()
  await expect(button, 'the model pill is on screen').toBeVisible({ timeout: 120_000 })
  await expect(button, 'the pill resolves this profile\'s model').not.toHaveText('', { timeout: 120_000 })
  await expect(button).toBeEnabled({ timeout: 30_000 })
}

/**
 * Boot one sandboxed Desktop: the default profile has mock connected + ghost
 * listed/unconnected, and profile `second` has its own connected mock. The
 * provider answers only what a scenario scripts, keyed by the turn's marker.
 */
async function withDesktop(label: string, run: (ctx: Run) => Promise<void>): Promise<void> {
  const provider = await startScriptedProvider()
  const sandbox = createCoreSandbox(label)

  fs.mkdirSync(sandbox.hermesHome, { recursive: true })
  // providerConfigYaml already writes providers.mock; add ghost beside it so
  // the picker lists a provider that cannot authenticate.
  fs.writeFileSync(
    path.join(sandbox.hermesHome, 'config.yaml'),
    providerConfigYaml(provider.url).replace('\nauxiliary:', `\n${GHOST_PROVIDER}\nauxiliary:`)
  )
  // Only MOCK_API_KEY exists: GHOST_API_KEY is deliberately absent.
  fs.writeFileSync(path.join(sandbox.hermesHome, '.env'), 'MOCK_API_KEY=core-e2e-key\n')
  // A second profile with its own connected mock provider and its own model.
  writeProviderHome(path.join(sandbox.hermesHome, 'profiles', 'second'), provider.url)

  const { app, page } = await launchCoreApp(coreAppEnv(sandbox))

  try {
    await waitForModelPill(page)
    await run({ app, page, provider })
  } finally {
    await app.close().catch(() => undefined)

    for (const proc of sandboxProcesses(sandbox)) {
      try {
        process.kill(proc.pid, 'SIGKILL')
      } catch {
        /* already gone */
      }
    }

    await provider.close()
    sandbox.cleanup()
  }
}

/** Open the composer's model menu and pick the listed-but-unconnected ghost model. */
async function pickGhostModel(page: Page): Promise<void> {
  await pill(page).click({ timeout: 30_000 })

  const search = page.getByRole('textbox', { name: 'Search models' })
  await expect(search, 'the model menu opens with its search field').toBeVisible({ timeout: 30_000 })
  await search.fill('ghost')

  const row = page.getByRole('menuitem').filter({ hasText: /Ghost Model/ }).first()
  await expect(row, 'the unconnected Ghost provider must be listed so it can be picked').toBeVisible({ timeout: 30_000 })
  await row.click()
}

/** Switch the rail to another profile and wait for its composer to come back. */
async function switchToProfile(page: Page, name: string): Promise<void> {
  const inRail = page.locator('[data-slot="profile-rail"]').getByRole('button', { name: new RegExp(`^${name}(,|$)`) })
  // In the redesigned IA the rail is optional and profiles are listed as agent
  // rows in the sidebar ("Profiles → Agents"); opening one switches to it.
  const agentRow = page.getByRole('button', { name, exact: true }).first()

  if ((await inRail.count()) > 0) {
    await inRail.first().click()
  } else if ((await agentRow.count()) > 0) {
    await agentRow.click()
  } else {
    await page.locator('[data-slot="profile-rail"] [data-slot="profile-dropdown"]').click()
    await page.getByRole('menuitemradio', { name }).click()
  }

  await waitForModelPill(page)
}

test('an unconnected provider is refused at pick time and never sticks in the pill', async () => {
  await withDesktop('stuck-model-refuse', async ({ page }) => {
    await expect(pill(page)).toContainText(/mock/i, { timeout: 120_000 })

    await pickGhostModel(page)

    // A refusal naming the provider, before any send. (RED today: the pick is
    // accepted silently and nothing is said.)
    await expect
      .soft(page.getByText(REFUSAL).first(), 'picking Ghost without a key must be refused by name')
      .toBeVisible({ timeout: 15_000 })

    // The broken pick must not stick: the pill keeps the model that can run.
    await expect(pill(page), 'the pill must still show the connected model').toContainText(/mock/i, {
      timeout: 15_000
    })
  })
})

test("profile second's composer shows its own model, not the default profile's ghost pick", async () => {
  await withDesktop('stuck-model-profile', async ({ page, provider }) => {
    await expect(pill(page)).toContainText(/mock/i, { timeout: 120_000 })

    await pickGhostModel(page)

    await switchToProfile(page, 'second')

    // second is configured with its own connected mock provider; the default
    // profile's unconnected pick must not follow the user here.
    await expect
      .soft(pill(page), 'profile second must show its own model, not Ghost')
      .toContainText(/mock/i, { timeout: 15_000 })
    await expect.soft(pill(page), 'Ghost must not be painted in another profile').not.toContainText(/ghost/i, {
      timeout: 15_000
    })

    // And the turn actually runs: second's own model answers.
    const userMarker = `U1-prof${nonce}`
    const replyMarker = `A1-prof${nonce}`
    provider.script(userMarker, [{ text: [`${replyMarker} `, 'done'] }])
    await send(page, `${userMarker} hello`)
    await expect(page.getByText(replyMarker).first(), 'the scripted reply for profile second').toBeVisible({
      timeout: 90_000
    })
  })
})

test("Settings → Model → Main model renders profile second's model instead of a stuck skeleton", async () => {
  await withDesktop('stuck-model-settings', async ({ page }) => {
    await switchToProfile(page, 'second')

    // The destination the Settings → Model → Main model row lives at.
    await page.evaluate(() => {
      window.location.hash = '#/settings?tab=config:model&page=main'
    })

    // The Main model control is only painted once the page's profile-scoped
    // reads resolve; a skeleton that never resolves leaves this select absent.
    const modelSelect = page.getByRole('combobox', { name: 'Model' })
    await expect(modelSelect, 'the Main model row must render within 30s').toBeVisible({ timeout: 30_000 })
    await expect(modelSelect, "the Main model row shows second's own model").toContainText(/mock/i)
  })
})

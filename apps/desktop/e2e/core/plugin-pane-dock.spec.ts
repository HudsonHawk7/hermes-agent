import * as fs from 'node:fs'
import * as path from 'node:path'

import { _electron, type ElectronApplication, expect, type Page, test, type TestInfo } from '@playwright/test'

import { resolveElectronBinary } from '../electron-binary'

import {
  composer,
  coreAppEnv,
  createCoreSandbox,
  DESKTOP_ROOT,
  REPO_ROOT,
  writeProviderHome
} from './harness'
import { startScriptedProvider } from './provider'

// A plugin pane that declares `dock: { pane: 'workspace', pos: 'right' }` lives on the right of the chat and is
// never a tab of a chat zone, so opening a new session or a group chat can never bury it. The pane here is a
// fixture plugin written into the sandbox desktop-plugins root; the group chat is created through the real Bots
// pane. Only inference is faked.
const PLUGIN_ID = 'fixture-dock'
const PANE_TAG = 'fixture-dock-body'
const DESK_PANE_ID = `${PLUGIN_ID}:desk`

const PLUGIN_JS = `
import { PANES_AREA } from '@hermes/plugin-sdk'
import { jsx } from 'react/jsx-runtime'

export default {
  id: '${PLUGIN_ID}',
  name: 'Fixture dock pane',
  register(ctx) {
    ctx.registerMany([{
      id: 'desk',
      area: PANES_AREA,
      title: 'Fixture desk',
      data: { placement: 'right', collapsible: true, dock: { pane: 'workspace', pos: 'right' }, width: '380px', minWidth: '320px' },
      render: () => jsx('div', { 'data-testid': '${PANE_TAG}', style: { padding: 12 }, children: 'Fixture desk body' })
    }])
  }
}
`

interface ZoneFacts {
  deskGroup: null | { id: string; tabs: string[] }
  deskBox: null | { left: number; right: number; width: number }
  chatBox: null | { left: number; right: number }
  windowWidth: number
}

async function zoneFacts(page: Page): Promise<ZoneFacts> {
  return page.evaluate(
    ({ tag }) => {
      const desk = [...document.querySelectorAll<HTMLElement>(`[data-testid="${tag}"]`)].find(el => {
        const r = el.getBoundingClientRect()

        return r.width > 0 && r.height > 0 && !el.closest('[data-pane-hidden]')
      })

      const group = desk?.closest<HTMLElement>('[data-tree-group]')
      const deskRect = desk?.getBoundingClientRect()

      const composer = [
        ...document.querySelectorAll<HTMLElement>('[data-slot="composer-root"] [contenteditable="true"]')
      ].find(el => el.getBoundingClientRect().width > 0 && !el.closest('[data-pane-hidden]'))

      const chatRect = composer?.getBoundingClientRect()

      return {
        deskGroup: group
          ? {
              id: group.getAttribute('data-tree-group') ?? '',
              tabs: [...group.querySelectorAll<HTMLElement>('[data-tree-tab]')].map(
                tab => tab.getAttribute('data-tree-tab') ?? ''
              )
            }
          : null,
        deskBox: deskRect ? { left: deskRect.left, right: deskRect.right, width: deskRect.width } : null,
        chatBox: chatRect ? { left: chatRect.left, right: chatRect.right } : null,
        windowWidth: window.innerWidth
      }
    },
    { tag: PANE_TAG }
  )
}

/** The desk is on screen, right of the chat, and shares its zone with no chat tab. */
async function expectDeskDockedRight(page: Page, when: string) {
  await expect
    .poll(async () => (await zoneFacts(page)).deskBox !== null, { message: `desk visible ${when}`, timeout: 30_000 })
    .toBe(true)

  const facts = await zoneFacts(page)
  const note = `${when}: ${JSON.stringify(facts)}`

  expect(facts.deskBox!.left, `desk sits right of the chat ${note}`).toBeGreaterThanOrEqual(
    (facts.chatBox?.right ?? 0) - 1
  )
  expect(facts.deskGroup!.tabs.filter(id => /^(workspace|session-tile:|plugin-workspace:)/.test(id)), note).toEqual([])
}

interface Desktop {
  app: ElectronApplication
  page: Page
  pageErrors: string[]
  shot: (name: string) => Promise<void>
  close: () => Promise<void>
}

/** A sandboxed Desktop with the fixture plugin enabled. `savedLayout` is written into the renderer's own
 *  storage before the reload that loads the plugin, exactly where Desktop persists its layout. */
async function openDesktop(testInfo: TestInfo, savedLayout?: object): Promise<Desktop> {
  const provider = await startScriptedProvider()
  const sandbox = createCoreSandbox('plugin-pane-dock')

  writeProviderHome(
    sandbox.hermesHome,
    provider.url,
    `nous:
  guest: false
onboarding:
  run: false
plugins:
  enabled:
    - ${PLUGIN_ID}
`
  )
  writeProviderHome(path.join(sandbox.hermesHome, 'profiles', 'programmer'), provider.url, '', 'off')
  writeProviderHome(path.join(sandbox.hermesHome, 'profiles', 'reviewer'), provider.url, '', 'off')

  const pluginDir = path.join(sandbox.hermesHome, 'desktop-plugins', PLUGIN_ID)
  fs.mkdirSync(pluginDir, { recursive: true })
  fs.writeFileSync(path.join(pluginDir, 'plugin.js'), PLUGIN_JS)

  const videoDir = testInfo.outputPath('video')
  fs.mkdirSync(videoDir, { recursive: true })

  const app = await _electron.launch({
    executablePath: resolveElectronBinary([DESKTOP_ROOT, REPO_ROOT]),
    args: [DESKTOP_ROOT, '--disable-gpu', '--no-sandbox'],
    env: coreAppEnv(sandbox, {
      APPDATA: path.join(sandbox.home, 'AppData', 'Roaming'),
      HERMES_DISABLE_LAZY_INSTALLS: '1',
      HERMES_INSTALL_STATE_DIR: path.join(sandbox.root, 'install-state'),
      LOCALAPPDATA: path.join(sandbox.home, 'AppData', 'Local'),
      USERPROFILE: sandbox.home
    }),
    cwd: DESKTOP_ROOT,
    recordVideo: { dir: videoDir, size: { width: 1280, height: 860 } }
  })

  const page = await app.firstWindow()
  const pageErrors: string[] = []
  page.on('pageerror', error => pageErrors.push(String(error)))

  // The hidden e2e window never reports isVisible(), so the harness waitForInteractive cannot be used.
  await expect(page.getByRole('button', { name: 'Backend ready' })).toBeVisible({ timeout: 180_000 })
  await page.evaluate(
    ({ id, layout }) => {
      const key = 'hermes.desktop.pluginDecisions.v2'
      localStorage.setItem(key, JSON.stringify({ ...JSON.parse(localStorage.getItem(key) || '{}'), [id]: true }))

      if (layout) {
        localStorage.setItem('hermes.desktop.layoutTree.v2', JSON.stringify(layout))
      }
    },
    { id: PLUGIN_ID, layout: savedLayout ?? null }
  )
  await page.reload({ waitUntil: 'domcontentloaded' })
  await expect(page.getByRole('button', { name: 'Backend ready' })).toBeVisible({ timeout: 180_000 })
  await expect(composer(page)).toBeVisible()

  const noThanks = page.getByRole('button', { name: 'No thanks' })

  if (await noThanks.count()) {
    await noThanks.click()
  }

  const rail = page.getByRole('button', { name: 'Show right sidebar' })

  if (await rail.count()) {
    await rail.click()
  }

  return {
    app,
    page,
    pageErrors,
    shot: async name => {
      await page.screenshot({ path: testInfo.outputPath(`${name}.png`), timeout: 20_000 }).catch(() => undefined)
    },
    close: async () => {
      await app.close().catch(() => undefined)
      await provider.close()
      sandbox.cleanup()
    }
  }
}

async function newSessionTab(page: Page) {
  await page.getByRole('button', { name: 'New session tab' }).first().click()
  await expect(page.getByRole('tab', { name: 'New session' })).not.toHaveCount(0)
}

/** A group chat made through the real Bots pane (Programmer + Reviewer), left on screen. */
async function createGroupChat(page: Page) {
  await page
    .getByRole('button', { name: 'Bots', exact: true })
    .or(page.getByRole('tab', { name: 'Bots', exact: true }))
    .first()
    .click()
  await page.getByRole('button', { name: 'New bot or group chat' }).click()
  await page.getByRole('menuitem', { name: 'New Group Chat' }).click()
  const dialog = page.getByRole('dialog', { name: 'New Group Chat' })

  for (const member of ['Programmer', 'Reviewer']) {
    await dialog.getByText(member, { exact: true }).locator('xpath=ancestor::label').getByRole('checkbox').click()
  }

  await dialog.getByRole('textbox', { name: 'Group name' }).fill('Dock probe')
  await dialog.getByRole('button', { name: 'Create group (2)' }).click()
  await expect(page.getByRole('textbox', { name: 'Group message', exact: true }).filter({ visible: true })).toBeVisible()
}

// A fresh boot never strands the pane, so this test guards the happy path (it passes without the repair). The
// saved-layout test below is the regression gate: it fails on load without the repair.
test('a plugin pane declaring a right dock opens on the right and stays there across a new session and a group chat on a fresh boot', async () => {
  test.setTimeout(420_000)
  const desktop = await openDesktop(test.info())

  try {
    const { page } = desktop

    await test.step('the pane opens on the right at boot', async () => {
      await expectDeskDockedRight(page, 'at boot')
      await desktop.shot('1-boot')
    })

    await test.step('a new session tab does not bury it', async () => {
      await newSessionTab(page)
      await expectDeskDockedRight(page, 'after a new session tab')
      await desktop.shot('2-new-session')
    })

    await test.step('a group chat does not bury it', async () => {
      await createGroupChat(page)
      await expectDeskDockedRight(page, 'after a group chat')
      await desktop.shot('3-group-chat')
    })

    expect(desktop.pageErrors).toEqual([])
  } finally {
    await desktop.close()
  }
})

// The GM's saved layout carried the desk as a tab of a chat zone, behind the chat. The shape is written into the
// renderer's storage where Desktop persists it, then Desktop loads it.
test('a saved layout with the pane stacked behind the chat is repaired on load and stays repaired', async () => {
  test.setTimeout(420_000)

  const desktop = await openDesktop(test.info(), {
    type: 'split',
    id: 'saved-root',
    orientation: 'row',
    weights: [1, 3],
    children: [
      { type: 'group', id: 'saved-sessions', panes: ['sessions', 'hermes-bots:pane'], active: 'sessions' },
      { type: 'group', id: 'saved-chat', panes: ['workspace', DESK_PANE_ID], active: 'workspace' }
    ]
  })

  try {
    await test.step('the pane is back on the right of the chat on load', async () => {
      await expectDeskDockedRight(desktop.page, 'after loading the saved layout')
      await desktop.shot('1-repaired')
    })

    await test.step('a new session tab does not bury it', async () => {
      await newSessionTab(desktop.page)
      await expectDeskDockedRight(desktop.page, 'after a new session tab')
      await desktop.shot('2-new-session')
    })

    await test.step('the palette lists it, and one toggle hides it and the next brings it back', async () => {
      const { page } = desktop
      // Name the row, don't trust the highlight: the palette also lists the plugin's
      // "Fixture dock pane" page row, and cmdk puts the highlight on whichever row it
      // ranked first — Enter there opens the plugin page instead of toggling the tab.
      const row = page.getByRole('option', { name: /Toggle Fixture desk tab/ })
      const highlighted = async () => (await row.getAttribute('aria-selected')) === 'true'

      await page.keyboard.press('Control+K')
      await page.keyboard.type('Toggle Fixture desk tab')
      await expect(row).toBeVisible()

      // Walk the highlight onto it, the way a person does, then Enter.
      for (let press = 0; press < 3 && !(await highlighted()); press += 1) {
        await page.keyboard.press('ArrowDown')
      }

      await expect.poll(highlighted, { message: 'the toggle row carries the highlight' }).toBe(true)
      await page.keyboard.press('Enter')
      await expect.poll(async () => (await zoneFacts(page)).deskBox, { message: 'desk hidden by its toggle' }).toBeNull()

      // The toggle keeps the palette open (`keepOpen`), so the same row is still there, now
      // reading "off": the next Enter reveals the pane again.
      await expect(row).toBeVisible()

      for (let press = 0; press < 3 && !(await highlighted()); press += 1) {
        await page.keyboard.press('ArrowDown')
      }

      await expect.poll(highlighted, { message: 'the toggle row carries the highlight again' }).toBe(true)
      await page.keyboard.press('Enter')
      await expectDeskDockedRight(page, 'after toggling it back')
      await desktop.shot('3-palette-toggle')
      await page.keyboard.press('Escape')
    })

    await test.step('a group chat opened on the repaired layout does not bury it', async () => {
      await createGroupChat(desktop.page)
      await expectDeskDockedRight(desktop.page, 'after a group chat on the repaired layout')
      await desktop.shot('4-group-chat')
    })

    expect(desktop.pageErrors).toEqual([])
  } finally {
    await desktop.close()
  }
})

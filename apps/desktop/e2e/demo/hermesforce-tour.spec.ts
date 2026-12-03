/**
 * The HermesForce desktop demo video: the real app (built dist + `hermes
 * serve`) against the mock inference server with scripted, safe-for-work
 * replies, driven at human speed with a visible cursor and recorded.
 *
 * Runs only when HERMES_DEMO_DIR names an output folder, so the e2e suite
 * skips it. Output: <HERMES_DEMO_DIR>/hermesforce-tour/hermesforce-tour.webm
 * plus hermesforce-tour.scenes.json for the narration builder.
 */

import * as fs from 'node:fs'
import * as path from 'node:path'

import { _electron, expect, test } from '@playwright/test'

import { writeEnvFile, writeMockProviderConfig } from '../../../../tests-js/scripts/mock-provider-config'
import { startMockServer } from '../../../../tests-js/scripts/mock-server'
import {
  buildAppEnv,
  closeDesktopApp,
  createSandbox,
  findElectron,
  type MockBackendFixture,
  rememberLaunchedElectronPid,
  waitForAppReady
} from '../fixtures'

import { DEMO_DIR_VARIABLE, demoOutputRoot, DemoRecorder } from './demo-recorder'

const DESKTOP_ROOT = path.resolve(import.meta.dirname, '..', '..')
const NAME = 'hermesforce-tour'
const WIDTH = 1600
const HEIGHT = 900

const DEMO_QUESTION = 'Morning Hera. How is the demo coming along?'

const DEMO_REPLY =
  'Morning! The demo rig is recording now. Every product gets a human-speed tour with a narrator, and Force 2.1 is already done.'

const BUILD_QUESTION = 'Show my brother how a new feature gets built.'

const BUILD_REPLY =
  'Kyber breaks the idea into stories, I build it, Probe proves it through the real app, and JocastaNu reviews it before anything merges.'

const TOUR_SECTIONS = ['Scheduled jobs']

function scriptedReply(prompt: string): string {
  if (prompt.includes('demo')) {
    return DEMO_REPLY
  }

  if (prompt.includes('feature')) {
    return BUILD_REPLY
  }

  return 'On it.'
}

test.describe('HermesForce desktop demo recording', () => {
  test.skip(demoOutputRoot() === null, `${DEMO_DIR_VARIABLE} is not set; demo recordings run only on request.`)
  test.setTimeout(6 * 60_000)

  test('tours the desktop app at human speed with a scripted crew chat', async () => {
    const outDir = path.join(demoOutputRoot()!, NAME)
    const rawDir = path.join(outDir, 'raw')
    fs.mkdirSync(rawDir, { recursive: true })

    const mock = await startMockServer({ replyForPrompt: scriptedReply })
    const sandbox = createSandbox('demo')
    fs.writeFileSync(
      path.join(sandbox.userDataDir, 'window-state.json'),
      JSON.stringify({ x: 0, y: 0, width: WIDTH, height: HEIGHT, isMaximized: false }, null, 2),
      'utf8'
    )
    writeMockProviderConfig(sandbox.hermesHome, mock.url)
    writeEnvFile(sandbox.hermesHome, 'e2e-mock-key', mock.url)

    const app = await _electron.launch({
      executablePath: findElectron(),
      args: [DESKTOP_ROOT, '--disable-gpu', '--no-sandbox'],
      env: buildAppEnv(sandbox),
      cwd: DESKTOP_ROOT,
      recordVideo: { dir: rawDir, size: { width: WIDTH, height: HEIGHT } }
    })

    rememberLaunchedElectronPid(app.process().pid)
    const page = await app.firstWindow()

    const fixture: MockBackendFixture = {
      app,
      page,
      mock,
      mockUrl: mock.url,
      sandbox,
      cleanup: async () => {
        await closeDesktopApp(app, { hermesHome: sandbox.hermesHome, userDataDir: sandbox.userDataDir })
        await mock.close()
        sandbox.cleanup()
      }
    }

    const demo = new DemoRecorder(page, NAME, outDir, WIDTH, HEIGHT)

    try {
      await waitForAppReady(fixture, 90_000)
      await demo.installCursor()

      demo.scene('HermesForce desktop')
      await demo.pause(4000)

      const composer = page
        .locator('[data-slot="composer-root"]')
        .locator('[contenteditable="true"]:visible, textarea:not([aria-hidden="true"]):not(.sr-only):visible')
        .first()

      demo.scene('Ask about the demo')
      await demo.glideClick(composer)
      await demo.type(DEMO_QUESTION)
      await page.keyboard.press('Enter')
      await expect(page.getByText(DEMO_REPLY)).toBeVisible({ timeout: 60_000 })
      await demo.pause(6000)

      demo.scene('How a feature ships')
      await demo.glideClick(composer)
      await demo.type(BUILD_QUESTION)
      await page.keyboard.press('Enter')
      await expect(page.getByText(BUILD_REPLY)).toBeVisible({ timeout: 60_000 })
      await demo.pause(7000)

      const sidebar = page.locator('[data-slot="sidebar"]')

      for (const section of TOUR_SECTIONS) {
        demo.scene(section)
        await demo.glideClick(sidebar.getByText(section, { exact: true }))
        await demo.pause(6000)
        await page.keyboard.press('Escape')
        await demo.pause(1200)
      }

      demo.scene('Back to the chat')
      await demo.glideClick(sidebar.getByText(DEMO_QUESTION.slice(0, 20)))
      await demo.pause(3000)

      await expect(page.locator('[role="alert"]:visible')).toHaveCount(0)
      expect(mock.receivedPrompts.some(p => p.includes('demo'))).toBe(true)
    } finally {
      const video = page.video()

      for (const [label, dir] of [['hermes-home', sandbox.hermesHome], ['electron-user-data', sandbox.userDataDir]]) {
        const logs = path.join(dir, 'logs')

        if (fs.existsSync(logs)) {
          fs.cpSync(logs, path.join(outDir, 'logs', label), { recursive: true })
        }
      }

      await fixture.cleanup()

      if (video) {
        fs.renameSync(await video.path(), demo.videoPath)
      }

      demo.writeSceneLog()
    }

    expect(fs.statSync(demo.videoPath).size).toBeGreaterThan(100_000)
  })
})

/**
 * A staged build shows the banner. Nothing restarts until Restart now.
 * The composer text typed before the click is still there.
 *
 * Prerequisite: `pnpm run build` so dist/ exists. The spec plants a stamp
 * beside apps/desktop and does not pack into release/.
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import { expect, test } from './test'
import { type MockBackendFixture, setupMockBackend, waitForAppReady } from './fixtures'

const desktopDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const stagedDir = path.join(desktopDir, 'staged-build')
let fixture: MockBackendFixture | null = null

/** The gateway cover sits on the composer until the backend is up. This spec
 *  does not need the gateway. Let clicks reach the composer if that cover is up. */
async function revealComposer(page: import('@playwright/test').Page): Promise<void> {
  await expect(page.getByTestId('staged-update-banner')).toBeVisible({ timeout: 60_000 })
  await page.evaluate(() => {
    const style = document.createElement('style')
    style.textContent = '[class*="z-(--z-connecting)"] { pointer-events: none !important; opacity: 0 !important; }'
    document.head.appendChild(style)
    document.querySelector<HTMLElement>('[data-slot="dialog-close-button"]')?.click()
  })
}

test.setTimeout(180_000)

test.beforeAll(async () => {
  fs.mkdirSync(stagedDir, { recursive: true })
  fs.writeFileSync(path.join(stagedDir, 'install-stamp.json'), JSON.stringify({
    commit: 'staged-e2e-not-running',
    builtAt: '2099-01-01T00:00:00.000Z',
    version: '0.0.0-e2e',
    updateMechanism: 'manual'
  }))
  fixture = await setupMockBackend()
  await revealComposer(fixture.page)
  await waitForAppReady(fixture, 60_000)
})

test.afterAll(async () => {
  try {
    await fixture?.cleanup()
  } catch {
    // The shared desktop afterAll may already have closed Electron.
  }
  fixture = null
  fs.rmSync(stagedDir, { recursive: true, force: true })
})

test('a staged build shows the banner and nothing restarts until the button', async () => {
  const page = fixture!.page
  const pid = fixture!.app.process().pid

  await expect(page.getByTestId('staged-update-banner')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Restart now' })).toBeVisible()

  const composer = page.locator('[contenteditable="true"]').first()
  await composer.click()
  await composer.pressSequentially('keep this text')
  await page.waitForTimeout(1500)

  expect(fixture!.app.process().pid).toBe(pid)
  await expect(composer).toContainText('keep this text')
})

test('Restart now keeps the typed text; it does not close the window when there is nothing to swap in', async () => {
  const page = fixture!.page
  const pid = fixture!.app.process().pid
  const composer = page.locator('[contenteditable="true"]').first()
  await composer.click()
  await composer.pressSequentially('keep this text')

  await page.getByRole('button', { name: 'Restart now' }).click()
  await page.waitForTimeout(1000)

  expect(fixture!.app.process().pid).toBe(pid)
  await expect(composer).toContainText('keep this text')
  await expect(page.getByTestId('staged-update-banner')).toContainText('No staged build to restart into')
})

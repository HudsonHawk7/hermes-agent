/**
 * One Ollama endpoint, in code: Settings > Endpoints lists one row per distinct endpoint.
 *
 * `ollama launch hermes` writes `providers.ollama-launch` next to the endpoint the user already
 * named (`providers.ollama`) on the same URL and the same key, so the panel used to show one
 * server twice, both rows "Active". The gateway folds that in the list route (and `hermes doctor
 * --fix` / the config migration fold it on disk); this spec drives the real hidden Desktop window
 * against a sandbox home seeded with both entries and proves the panel shows one row, whose Edit
 * form carries the endpoint's own model.
 *
 * Build dist/ separately (`node scripts/build.mjs` in apps/desktop), then run with the worktree
 * venv as HERMES_DESKTOP_PYTHON. No inference happens: the fixture server only answers /v1/models.
 *
 * The sandbox helpers are inlined rather than taken from ./fixtures because that module pulls in
 * the repo-root JS smoke scripts, whose dependencies are not installed alongside the app's.
 */
import * as fs from 'node:fs'
import * as http from 'node:http'
import type * as net from 'node:net'
import * as os from 'node:os'
import * as path from 'node:path'

import { resolveElectronBinary } from './electron-binary'
import { stopSandboxGatewayDaemons } from './run-tmp-reaper'
import {
  _electron,
  collectErrorBanners,
  type ElectronApplication,
  expect,
  installErrorBannerGuard,
  type Page,
  test
} from './test'

const DESKTOP_ROOT = path.resolve(import.meta.dirname, '..')
const REPO_ROOT = path.resolve(DESKTOP_ROOT, '..', '..')
const MODEL = 'architect:v8-5-9b'
const NAMED = 'Ollama (ILUM local)'
const LAUNCHER = 'Ollama'

interface Sandbox {
  root: string
  hermesHome: string
  userDataDir: string
}

function createSandbox(prefix: string): Sandbox {
  // Real path: the backend resolves HERMES_HOME, so a symlinked temp dir would miss the sandbox.
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), `hermes-e2e-${prefix}-${Math.random()}`)))
  const hermesHome = path.join(root, 'hermes-home')
  const userDataDir = path.join(root, 'electron-user-data')
  fs.mkdirSync(hermesHome, { recursive: true })
  fs.mkdirSync(userDataDir, { recursive: true })
  fs.writeFileSync(
    path.join(userDataDir, 'window-state.json'),
    JSON.stringify({ x: 0, y: 0, width: 1220, height: 800, isMaximized: false }, null, 2)
  )
  fs.writeFileSync(path.join(userDataDir, 'zoom-state.json'), JSON.stringify({ zoomLevel: 0 }, null, 2))

  return { root, hermesHome, userDataDir }
}

function pythonBinary(): string {
  const python =
    process.env.HERMES_DESKTOP_PYTHON ??
    path.join(REPO_ROOT, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')

  if (!fs.existsSync(python)) {
    throw new Error('Set HERMES_DESKTOP_PYTHON to an isolated dependency-complete interpreter')
  }

  return python
}

/**
 * The app's own launch environment, minus everything the GM's machine owns: own HOME,
 * APPDATA/LOCALAPPDATA/TEMP, own Electron user data and own HERMES_HOME.
 */
function isolatedEnv(sandbox: Sandbox, python: string): Record<string, string> {
  const home = path.join(sandbox.root, 'home')
  const appDataDir = path.join(home, 'appdata')
  const localAppDataDir = path.join(home, 'localappdata')
  const tempDir = path.join(sandbox.root, 'temp')

  for (const dir of [home, appDataDir, localAppDataDir, tempDir]) {
    fs.mkdirSync(dir, { recursive: true })
  }

  const env: Record<string, string> = {
    PATH: process.env.PATH ?? '',
    HOME: home,
    USERPROFILE: home,
    APPDATA: appDataDir,
    LOCALAPPDATA: localAppDataDir,
    TMP: tempDir,
    TEMP: tempDir,
    HERMES_HOME: sandbox.hermesHome,
    HERMES_DESKTOP_USER_DATA_DIR: sandbox.userDataDir,
    HERMES_DESKTOP_TMPDIR: tempDir,
    HERMES_DESKTOP_IGNORE_EXISTING: '1',
    HERMES_DESKTOP_ISOLATED_BACKEND: '1',
    HERMES_DESKTOP_HERMES_ROOT: REPO_ROOT,
    HERMES_DESKTOP_SKIP_QUIT_CONFIRM: '1',
    HERMES_DESKTOP_SKIP_PROTOCOL_REGISTRATION: '1',
    HERMES_DESKTOP_E2E_HIDDEN: process.env.HERMES_DESKTOP_E2E_HIDDEN === '0' ? '0' : '1',
    HERMES_DESKTOP_PYTHON: python,
    // The worktree's own hermes_cli must be the one that serves the endpoints list route.
    PYTHONPATH: REPO_ROOT,
    PYTHONNOUSERSITE: '1',
    PYTHONDONTWRITEBYTECODE: '1'
  }

  for (const key of ['DISPLAY', 'XAUTHORITY', 'SYSTEMROOT', 'WINDIR', 'COMSPEC']) {
    if (process.env[key]) {
      env[key] = process.env[key]!
    }
  }

  return env
}

async function listen(server: net.Server): Promise<number> {
  return new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => resolve((server.address() as net.AddressInfo).port))
  })
}

/**
 * Seed the exact shape the GM hit: our named `providers.ollama` and the launcher's
 * `providers.ollama-launch`, same URL, no key on either. `_config_version` is current so the boot
 * migration does not fold it first — the panel's own list route has to.
 */
function seedDuplicateEndpointConfig(hermesHome: string, baseUrl: string): void {
  fs.writeFileSync(
    path.join(hermesHome, 'config.yaml'),
    JSON.stringify(
      {
        _config_version: 56,
        model: { provider: 'ollama', default: MODEL, base_url: `${baseUrl}/v1` },
        auxiliary: { title_generation: { enabled: false } },
        providers: {
          ollama: { name: NAMED, base_url: `${baseUrl}/v1`, model: MODEL },
          'ollama-launch': { name: LAUNCHER, base_url: `${baseUrl}/v1` }
        }
      },
      null,
      2
    )
  )
}

async function openCustomEndpoints(page: Page): Promise<void> {
  await page.getByRole('button', { name: 'Open settings', exact: true }).click()
  await page.getByRole('button', { name: 'Providers', exact: true }).click()
  await page.getByRole('button', { name: 'Custom Endpoints', exact: true }).click()
}

test('one Ollama row in Settings when the home has both provider entries', async () => {
  test.setTimeout(300_000)
  const sandbox = createSandbox('one-ollama')
  const python = pythonBinary()
  const env = isolatedEnv(sandbox, python)

  // Model discovery only: the panel needs no inference, and an unexpected chat POST must fail loudly.
  const endpoint = http.createServer((request, response) => {
    const models = request.url === '/v1/models'
    response.writeHead(models ? 200 : 404, { 'Content-Type': 'application/json' })
    response.end(
      JSON.stringify(
        models
          ? { object: 'list', data: [{ id: MODEL, object: 'model', owned_by: 'e2e-fixture' }] }
          : { error: 'This regression fixture only serves model discovery' }
      )
    )
  })

  let app: ElectronApplication | undefined
  let page: Page | undefined

  try {
    const baseUrl = `http://127.0.0.1:${await listen(endpoint)}`
    seedDuplicateEndpointConfig(sandbox.hermesHome, baseUrl)
    expect(
      fs.existsSync(path.join(DESKTOP_ROOT, 'dist/electron-main.mjs')),
      'Build desktop dist before E2E'
    ).toBe(true)

    app = await _electron.launch({
      executablePath: resolveElectronBinary([DESKTOP_ROOT, REPO_ROOT]),
      args: [DESKTOP_ROOT, '--disable-gpu', '--no-sandbox'],
      cwd: DESKTOP_ROOT,
      env: { ...env, HERMES_DESKTOP_APP_NAME: `OneOllamaE2E-${Date.now()}` }
    })
    page = await app.firstWindow()
    installErrorBannerGuard(page)

    await expect(page.getByRole('button', { name: 'Open settings', exact: true })).toBeVisible({
      timeout: 120_000
    })
    // The gateway must have answered before the panel's own route can list endpoints.
    await expect(page.locator('[data-slot="statusbar"]').getByText('ready', { exact: true })).toBeVisible({
      timeout: 180_000
    })
    await openCustomEndpoints(page)

    // One endpoint, one row: the named entry keeps its name and the launcher's duplicate is gone.
    await expect(page.getByText(NAMED, { exact: true })).toBeVisible({ timeout: 60_000 })
    await expect(page.getByText(LAUNCHER, { exact: true })).toHaveCount(0)
    await expect(page.getByText('Active', { exact: true })).toHaveCount(1)
    await page.screenshot({ path: test.info().outputPath('one-ollama-row.png') })

    // The Edit form writes this field back on Save, so it must be the model the endpoint serves.
    await page.getByText(NAMED, { exact: true }).click()
    const modelField = page.getByRole('combobox', { name: 'Default Model' })
    await expect(modelField).toBeVisible()
    expect(await modelField.inputValue()).toBe(MODEL)
    await page.screenshot({ path: test.info().outputPath('one-ollama-edit-form.png') })

    expect(await collectErrorBanners(page)).toEqual([])
  } finally {
    if (page && !page.isClosed()) {
      await test.info().attach('last-ui', {
        body: await page.locator('body').innerText(),
        contentType: 'text/plain'
      })
    }

    await app?.close()
    stopSandboxGatewayDaemons(sandbox.root, sandbox.hermesHome)
    await new Promise<void>(resolve => endpoint.close(() => resolve()))

    try {
      if (process.env.KEEP_E2E_SANDBOX === '1') {
        console.log(`kept sandbox: ${sandbox.root}`)
      } else {
        fs.rmSync(sandbox.root, { recursive: true, force: true })
      }
    } catch {
      // best-effort: a gateway still holding a file would otherwise fail the test
    }
  }
})

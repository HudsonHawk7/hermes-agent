/**
 * Shared E2E fixtures for the Hermes desktop Playwright suite.
 *
 * Two fixture modes:
 *
 *  1. `mockBackend` — starts a mock inference server, writes a config.yaml
 *     that points at it, and launches the desktop app so the full chain
 *     (electron → hermes serve → provider → inference → renderer) is
 *     exercised with a real backend but a fake LLM.
 *
 *  2. `noProvider` — launches the app with an empty config (no provider
 *     configured). The onboarding overlay should appear. Used to test the
 *     first-run flow without real credentials.
 *
 * Both modes launch the *dev* Electron app (`electron .` against the built
 * `dist/`), not the packaged binary. This avoids the multi-minute
 * `electron-builder --dir` step and matches `hermes desktop --source`. The
 * packaged-binary path is already covered by `launch.spec.ts`.
 *
 * Prerequisite: `pnpm run build` must have been run so that `dist/` exists.
 */

import { execFileSync } from 'node:child_process'
import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'

import { _electron, type ElectronApplication, expect, type Page, test } from '@playwright/test'

import { waitForChatReady } from '../../../tests-js/scripts/desktop-chat-smoke'
import { writeEnvFile, writeMockProviderConfig } from '../../../tests-js/scripts/mock-provider-config'
import { type MockServerOptions, startMockServer } from '../../../tests-js/scripts/mock-server'
import { isDesktopE2eHidden } from '../electron/e2e-hidden'

import { electronProcessesMatching, sandboxProcessesOf } from './core/process-census'
import { resolveElectronBinary } from './electron-binary'
import { stopSandboxGatewayDaemons } from './run-tmp-reaper'
import { installErrorBannerGuard } from './test'
import { seedUiPreferences } from './ui-preferences-seed'

const DESKTOP_ROOT = path.resolve(import.meta.dirname, '..')
const REPO_ROOT = path.resolve(DESKTOP_ROOT, '..', '..')
const RELEASE_ROOT = path.join(DESKTOP_ROOT, 'release')

/**
 * List Windows processes whose command line contains `gateway run`.
 * Returns pid + command line. Empty on non-Windows or when listing fails.
 */
export function listGatewayRunProcesses(): Array<{ pid: number; commandLine: string }> {
  if (process.platform !== 'win32') {
    return []
  }

  try {
    // PowerShell keeps cmdline readable; wmic is removed on some hosts.
    const raw = execFileSync(
      'powershell.exe',
      [
        '-NoProfile',
        '-Command',
        "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and ($_.CommandLine -like '*gateway run*') } | ForEach-Object { '{0}|{1}' -f $_.ProcessId, ($_.CommandLine -replace '[\\r\\n]',' ') }",
      ],
      { encoding: 'utf8', timeout: 30_000, windowsHide: true },
    )

    const out: Array<{ pid: number; commandLine: string }> = []

    for (const line of raw.split(/\r?\n/)) {
      const trimmed = line.trim()

      if (!trimmed || !trimmed.includes('|')) {
        continue
      }

      const bar = trimmed.indexOf('|')
      const pid = Number(trimmed.slice(0, bar))
      const commandLine = trimmed.slice(bar + 1)

      if (Number.isFinite(pid) && pid > 0) {
        out.push({ pid, commandLine })
      }
    }

    return out
  } catch {
    return []
  }
}

/** Tree-kill a PID (`taskkill /T /F` on Windows, process group kill elsewhere). No-op on failure. */
export function killProcessTree(pid: number): void {
  if (!Number.isFinite(pid) || pid <= 0) {
    return
  }

  if (process.platform === 'win32') {
    try {
      execFileSync('taskkill', ['/PID', String(pid), '/T', '/F'], {
        stdio: 'ignore',
        windowsHide: true,
      })
    } catch {
      // already gone
    }

    return
  }

  try {
    process.kill(-pid, 'SIGKILL')
  } catch {
    try {
      process.kill(pid, 'SIGKILL')
    } catch {
      // already gone
    }
  }
}

/** True while `pid` is still a live OS process. */
export function isProcessAlive(pid: number): boolean {
  if (!Number.isFinite(pid) || pid <= 0) {
    return false
  }

  try {
    process.kill(pid, 0)

    return true
  } catch {
    return false
  }
}

/** Electron PIDs launched by this worker (for afterAll leak assert). */
const launchedElectronPids = new Set<number>()

export function rememberLaunchedElectronPid(pid: number | undefined): void {
  if (typeof pid === 'number' && Number.isFinite(pid) && pid > 0) {
    launchedElectronPids.add(pid)
  }
}

export function launchedElectronPidSnapshot(): number[] {
  return [...launchedElectronPids]
}

/**
 * Close Playwright's ElectronApplication, then force-kill the process tree
 * even when close hangs or the test failed mid-flight. Also reaps sandbox
 * gateway-run orphans when hermesHome is provided.
 */
export async function closeDesktopApp(
  app: ElectronApplication | null | undefined,
  options: { hermesHome?: string; userDataDir?: string } = {},
): Promise<void> {
  let pid: number | undefined

  try {
    pid = app?.process()?.pid
  } catch {
    pid = undefined
  }

  if (app) {
    try {
      await Promise.race([
        app.close().catch(() => undefined),
        new Promise<void>(resolve => {
          setTimeout(resolve, 8_000)
        }),
      ])
    } catch {
      // continue into force-kill
    }
  }

  if (pid) {
    killProcessTree(pid)

    // Windows can take a beat to reap the tree after taskkill.
    const deadline = Date.now() + 2_000

    while (Date.now() < deadline && isProcessAlive(pid)) {
      try {
        execFileSync('powershell.exe', ['-NoProfile', '-Command', 'Start-Sleep -Milliseconds 150'], {
          stdio: 'ignore',
          windowsHide: true,
        })
      } catch {
        // ignore
      }

      killProcessTree(pid)
    }
  }

  // Child gpu/renderer processes can detach from a dead main on Windows; kill
  // any Electron still pointing at this sandbox's userData / HERMES_HOME.
  for (const marker of [options.userDataDir, options.hermesHome]) {
    if (!marker) {
      continue
    }

    for (const proc of electronProcessesMatching(marker)) {
      killProcessTree(proc.pid)
    }
  }

  if (options.hermesHome) {
    reapSandboxGatewayRuns(options.hermesHome)
  }
}

/**
 * afterAll leak assert: any Electron PID this worker launched must be gone.
 * Force-kills stragglers, waits briefly, then throws if any remain so the suite fails loudly.
 */
export function assertNoLaunchedElectronsLeft(): void {
  const candidates = [...launchedElectronPids]
  const stillAlive = () => candidates.filter(isProcessAlive)
  let leftovers = stillAlive()

  for (const pid of leftovers) {
    killProcessTree(pid)
  }

  if (leftovers.length > 0) {
    const deadline = Date.now() + 3_000

    while (Date.now() < deadline && stillAlive().length > 0) {
      try {
        execFileSync('powershell.exe', ['-NoProfile', '-Command', 'Start-Sleep -Milliseconds 200'], {
          stdio: 'ignore',
          windowsHide: true,
        })
      } catch {
        // ignore
      }

      for (const pid of stillAlive()) {
        killProcessTree(pid)
      }
    }
  }

  leftovers = stillAlive()

  if (leftovers.length > 0) {
    throw new Error(
      `Desktop e2e leaked Electron process tree(s) after cleanup: pids ${leftovers.join(', ')}`,
    )
  }
}

/**
 * Reap `hermes_cli.main gateway run` orphans left by a sandbox desktop session.
 *
 * On Windows the cmdline is just `gateway run --quiet` (no HERMES_HOME path),
 * so matching by path never hits. Use the sandbox `gateway.lock` pid(s) and
 * tree-kill them — same approach as e2e/core/harness stopSandboxGatewayDaemons.
 */
export function reapSandboxGatewayRuns(hermesHome: string): {
  after: Array<{ pid: number; commandLine: string }>
  before: Array<{ pid: number; commandLine: string }>
  killed: number[]
  lockPids: number[]
} {
  const before = listGatewayRunProcesses()
  const killed: number[] = []
  const lockPids: number[] = []

  const profilesDir = path.join(hermesHome, 'profiles')

  const homes = [
    hermesHome,
    ...(fs.existsSync(profilesDir)
      ? fs.readdirSync(profilesDir).map(name => path.join(profilesDir, name))
      : []),
  ]

  for (const home of homes) {
    try {
      const raw = fs.readFileSync(path.join(home, 'gateway.lock'), 'utf8')
      const pid = Number(JSON.parse(raw)?.pid)

      if (Number.isInteger(pid) && pid > 0) {
        lockPids.push(pid)
        killProcessTree(pid)
        killed.push(pid)
      }
    } catch {
      // no lock / unreadable
    }
  }

  // Second pass: the environment census. A `gateway run` whose lock is already gone — or was never
  // written because the worker died mid-spec — shows its home only in its own environment, so the
  // command-line pass below can never see it. `sandboxProcessesOf` compares environments.
  const killedSet = new Set(killed)

  for (const proc of sandboxProcessesOf(hermesHome)) {
    if (!killedSet.has(proc.pid)) {
      killProcessTree(proc.pid)
      killed.push(proc.pid)
      killedSet.add(proc.pid)
    }
  }

  // Last resort: a gateway-run whose command line does happen to name the home.
  for (const proc of listGatewayRunProcesses()) {
    const cmd = proc.commandLine.toLowerCase()
    const homeNeedle = hermesHome.replace(/\\/g, '/').toLowerCase()
    const homeNeedleWin = hermesHome.replace(/\//g, '\\').toLowerCase()

    if (
      (homeNeedle && cmd.includes(homeNeedle))
      || (homeNeedleWin && cmd.includes(homeNeedleWin))
    ) {
      if (!killedSet.has(proc.pid)) {
        killProcessTree(proc.pid)
        killed.push(proc.pid)
        killedSet.add(proc.pid)
      }
    }
  }

  if (killed.length > 0) {
    try {
      execFileSync('powershell.exe', ['-NoProfile', '-Command', 'Start-Sleep -Milliseconds 800'], {
        stdio: 'ignore',
        windowsHide: true,
      })
    } catch {
      // ignore
    }
  }

  const after = listGatewayRunProcesses()

  return { after, before, killed, lockPids }
}

// ─── Credential stripping (matches launch.spec.ts) ──────────────────────

const CREDENTIAL_SUFFIXES: string[] = [
  '_API_KEY',
  '_TOKEN',
  '_SECRET',
  '_PASSWORD',
  '_CREDENTIALS',
  '_ACCESS_KEY',
  '_PRIVATE_KEY',
  '_OAUTH_TOKEN',
]

const CREDENTIAL_NAMES = new Set([
  'ANTHROPIC_BASE_URL',
  'ANTHROPIC_TOKEN',
  'AWS_ACCESS_KEY_ID',
  'AWS_SECRET_ACCESS_KEY',
  'AWS_SESSION_TOKEN',
  'CUSTOM_API_KEY',
  'GEMINI_BASE_URL',
  'OPENAI_BASE_URL',
  'OPENROUTER_BASE_URL',
  'OLLAMA_BASE_URL',
  'GROQ_BASE_URL',
  'XAI_BASE_URL',
])

function isCredentialEnvVar(name: string): boolean {
  if (CREDENTIAL_NAMES.has(name)) {
    return true
  }

  return CREDENTIAL_SUFFIXES.some((suffix) => name.endsWith(suffix))
}

// Runtime state of whatever Hermes launched this run. A spec driven from inside
// an agent's terminal inherits HERMES_YOLO_MODE, HERMES_INTERACTIVE,
// HERMES_SESSION_ID…, and the sandboxed backend then skips approvals or binds
// the caller's session — the approval spec failed locally on the leaked yolo
// flag while CI (which never has these) stayed green. The fixtures set every
// HERMES_* the app needs themselves; only the harness's own knobs pass.
function isInheritedHermesRuntimeVar(name: string): boolean {
  return name.startsWith('HERMES_') && !name.startsWith('HERMES_DESKTOP_') && !name.startsWith('HERMES_E2E_')
}

function stripCredentials(env: Record<string, string | undefined>): Record<string, string> {
  const clean: Record<string, string> = {}

  for (const [key, value] of Object.entries(env)) {
    if (!value) {
      continue
    }

    if (isCredentialEnvVar(key) || isInheritedHermesRuntimeVar(key)) {
      continue
    }

    // Inherited from a Hermes-spawned agent shell: electron.exe runs as bare Node
    // and rejects --remote-debugging-port (Playwright launch dies).
    if (key === 'ELECTRON_RUN_AS_NODE') {
      continue
    }

    clean[key] = value
  }

  return clean
}

// ─── Sandbox creation ──────────────────────────────────────────────────

export interface Sandbox {
  root: string
  hermesHome: string
  userDataDir: string
  cleanup: () => void
}

export function createSandbox(prefix: string): Sandbox {
  // Canonical path: the backend resolves HERMES_HOME, so a symlinked tmpdir (macOS /var, a
  // symlinked scratch dir) would otherwise make every HERMES_HOME match against the sandbox miss.
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), `hermes-e2e-${prefix}-${Math.random()}`)))
  const hermesHome = path.join(root, 'hermes-home')
  const userDataDir = path.join(root, 'electron-user-data')

  fs.mkdirSync(hermesHome, { recursive: true })
  fs.mkdirSync(userDataDir, { recursive: true })

  // Write a fixed window-state.json so the Electron window opens at a
  // consistent size — helps with visual regression screenshots.  The
  // exact size is also enforced right before each screenshot (see
  // expectVisualSnapshot in visual-snapshot.ts) because window managers
  // may resize after launch.
  fs.writeFileSync(
    path.join(userDataDir, 'window-state.json'),
    JSON.stringify(
      { x: 0, y: 0, width: 1220, height: 800, isMaximized: false },
      null,
      2,
    ),
    'utf8',
  )

  // Pin Chromium actual-size zoom (level 0) for the suite. Playwright click
  // hit-testing and the committed visual baselines were calibrated at 100%,
  // so the suite must not drift if the product default (DEFAULT_ZOOM_LEVEL)
  // ever moves off 100% again.
  fs.writeFileSync(
    path.join(userDataDir, 'zoom-state.json'),
    JSON.stringify({ zoomLevel: 0 }, null, 2),
    'utf8',
  )

  return {
    root,
    hermesHome,
    userDataDir,
    cleanup: () => {
      // `app.close()` leaves the detached gateway the app dialled; alive, it
      // would also rewrite this home right after the rmSync below.
      stopSandboxGatewayDaemons(root, hermesHome)

      try {
        fs.rmSync(root, { recursive: true, force: true })
      } catch {
        // best-effort
      }
    },
  }
}

// ─── Config writing ─────────────────────────────────────────────────────


/**
 * Write an empty config (no providers). The desktop app should show the
 * onboarding overlay because no inference provider is configured.
 */
function writeEmptyConfig(hermesHome: string): void {
  const configPath = path.join(hermesHome, 'config.yaml')
  fs.writeFileSync(
    configPath,
    '# Auto-generated by E2E test fixtures — no providers configured\nonboarding:\n  run: true\n',
    'utf8'
  )
}

// ─── Env building ──────────────────────────────────────────────────────

/**
 * Build the environment for the Electron app process.
 *
 * Key env vars:
 *  - HERMES_HOME → sandbox hermes-home (isolated config/sessions)
 *  - HERMES_DESKTOP_USER_DATA_DIR → sandbox electron-user-data
 *  - HERMES_DESKTOP_IGNORE_EXISTING=1 → skip the installed runtime
 *    (we want the dev checkout at REPO_ROOT)
 *  - HERMES_DESKTOP_HERMES_ROOT → REPO_ROOT (dev checkout resolution)
 *  - HERMES_DESKTOP_APP_NAME → unique-ish per test (avoids single-instance lock)
 *  - XDG_RUNTIME_DIR → ensure Electron has a writable runtime dir on Linux
 */
export function buildAppEnv(sandbox: Sandbox, extra: Record<string, string> = {}): Record<string, string> {
  const clean = stripCredentials(process.env)

  // XDG_RUNTIME_DIR is needed for Electron on Linux when running in a
  // headless/CI context — without it the zygote may fail to initialize.
  if (!clean.XDG_RUNTIME_DIR && process.env.XDG_RUNTIME_DIR) {
    clean.XDG_RUNTIME_DIR = process.env.XDG_RUNTIME_DIR
  }

  // DISPLAY — needed for Electron to open a window.
  if (!clean.DISPLAY && process.env.DISPLAY) {
    clean.DISPLAY = process.env.DISPLAY
  }

  // Prefer the worktree venv on PATH so spawns never hit the live install's
  // hermes (which is often on the operator PATH and breaks version gates).
  const venvBin = process.platform === 'win32'
    ? path.join(REPO_ROOT, '.venv', 'Scripts')
    : path.join(REPO_ROOT, '.venv', 'bin')

  // Windows spawn() reads `Path`; Node also copies `PATH`. If only one is
  // updated, Electron still finds the live install's hermes first. A worktree
  // `venv` symlink into the live install then becomes the backend interpreter.
  const priorPath = clean.PATH ?? clean.Path ?? ''

  const nextPath = priorPath
    ? `${venvBin}${path.delimiter}${priorPath}`
    : venvBin

  clean.PATH = nextPath

  if (process.platform === 'win32') {
    clean.Path = nextPath
  }

  const worktreePython = process.platform === 'win32'
    ? path.join(REPO_ROOT, '.venv', 'Scripts', 'python.exe')
    : path.join(REPO_ROOT, '.venv', 'bin', 'python')

  if (!clean.HERMES_DESKTOP_PYTHON && fs.existsSync(worktreePython)) {
    clean.HERMES_DESKTOP_PYTHON = worktreePython
  }

  // Windows/Electron resolve userData via APPDATA + name. Point them at the
  // sandbox so a faked HOME never leaves Electron unable to resolve paths
  // (Architect 10/29 "Failed to get 'userData' path").
  const appDataDir = path.join(sandbox.root, 'appdata')
  const localAppDataDir = path.join(sandbox.root, 'localappdata')
  fs.mkdirSync(appDataDir, { recursive: true })
  fs.mkdirSync(localAppDataDir, { recursive: true })

  return {
    ...clean,
    HERMES_HOME: sandbox.hermesHome,
    HERMES_DESKTOP_USER_DATA_DIR: sandbox.userDataDir,
    HERMES_DESKTOP_IGNORE_EXISTING: '1',
    // One `hermes serve` per host, and profile roots are HOME-anchored
    // (`~/.hermes/profiles`, the default profile's own home): without both of
    // these a local e2e run attaches to the developer's running backend or
    // lists and writes their real profiles, and chats through their real
    // model and state.db instead of the sandbox + mock provider. CI never has
    // either, so only local runs ever took that path.
    HERMES_DESKTOP_ISOLATED_BACKEND: '1',
    HOME: sandbox.root,
    USERPROFILE: sandbox.root,
    APPDATA: appDataDir,
    LOCALAPPDATA: localAppDataDir,
    HERMES_DESKTOP_HERMES_ROOT: REPO_ROOT,
    HERMES_DESKTOP_APP_NAME: `HermesE2E-${Date.now()}`,
    // `app.close()` in teardown must exit even when a spec leaves a turn
    // mid-flight — otherwise the quit confirmation waits on a click that no
    // one is there to make, and the worker dies on a teardown timeout.
    HERMES_DESKTOP_SKIP_QUIT_CONFIRM: '1',
    // Never repoint the user's OS hermes:// handler (HKCU on Windows) at a test checkout.
    HERMES_DESKTOP_SKIP_PROTOCOL_REGISTRATION: '1',
    // Agent default: hide every BrowserWindow so CONNECTING popups never land
    // on the operator's screen. Set HERMES_DESKTOP_E2E_HIDDEN=0 to watch.
    HERMES_DESKTOP_E2E_HIDDEN: process.env.HERMES_DESKTOP_E2E_HIDDEN === '0' ? '0' : '1',
    // Clear dev-server override — we want the built dist/, not a vite server.
    // The dev-server check in main.ts looks for this env var; if it's set,
    // it loads from the vite URL instead of the local file.
    ...extra,
  }
}

// ─── Electron launch ────────────────────────────────────────────────────

/**
 * Verify that the desktop app has been built (dist/ exists). Playwright
 * tests can't run without it — the Electron main process loads
 * dist/electron-main.mjs and the renderer loads dist/index.html.
 */
function assertDistBuilt(): void {
  const distDir = path.join(DESKTOP_ROOT, 'dist')
  const electronMain = path.join(distDir, 'electron-main.mjs')
  const indexHtml = path.join(distDir, 'index.html')

  if (!fs.existsSync(electronMain)) {
    throw new Error(
      `Desktop dist not built. Run 'cd apps/desktop && pnpm run build' first.\n` +
        `Missing: ${electronMain}`,
    )
  }

  if (!fs.existsSync(indexHtml)) {
    throw new Error(
      `Desktop dist/index.html not found. Run 'cd apps/desktop && pnpm run build' first.\n` +
        `Missing: ${indexHtml}`,
    )
  }
}

/**
 * Find the Electron binary. In the nix devshell, `electron` is on PATH.
 * As a fallback, use the desktop package's node_modules/electron install.
 */
export function findElectron(): string {
  // In dev mode, we use the `electron` binary directly (not the packaged app).
  // The dev:electron script in package.json does exactly this: `electron .`
  // after building. We replicate that here.
  //
  // pnpm links `electron` into the desktop package, the workspace that
  // declares it. The rules live in ./electron-binary so they can be
  // unit-tested per platform.
  return resolveElectronBinary([DESKTOP_ROOT])
}

/**
 * Launch the desktop app in dev mode.
 *
 * @param sandbox  - isolated HERMES_HOME + userData
 * @param env      - the process environment (already has HERMES_HOME etc.)
 * @returns the ElectronApplication + first Page
 */
export async function launchDesktop(
  env: Record<string, string>,
): Promise<{ app: ElectronApplication; page: Page }> {
  assertDistBuilt()

  // Keep the Playwright parent aligned with the child so waitForAppReady
  // skips the visibility poll under hidden agent mode.
  if (env.HERMES_DESKTOP_E2E_HIDDEN && process.env.HERMES_DESKTOP_E2E_HIDDEN !== '0') {
    process.env.HERMES_DESKTOP_E2E_HIDDEN = env.HERMES_DESKTOP_E2E_HIDDEN
  }

  const electronBin = findElectron()

  // `electron .` loads from the package.json `main` field
  // (dist/electron-main.mjs after build).
  const app = await _electron.launch({
    executablePath: electronBin,
    args: [
      DESKTOP_ROOT, // `electron .` — the `.` is the desktop package dir
      '--disable-gpu',
      '--no-sandbox',
    ],
    env,
    cwd: DESKTOP_ROOT,
  })

  rememberLaunchedElectronPid(app.process().pid)

  const page = await app.firstWindow()

  // Install the error-banner guard so any [role="alert"] that appears
  // during a test is collected and surfaced in afterEach.
  installErrorBannerGuard(page)

  return { app, page }
}

// ─── Public fixtures ────────────────────────────────────────────────────

export interface MockBackendFixture {
  app: ElectronApplication
  page: Page
  mock: Awaited<ReturnType<typeof startMockServer>>
  mockUrl: string
  sandbox: Sandbox
  cleanup: () => Promise<void>
}

export interface MockBackendOptions {
  /**
   * Script and stream behavior for the mock inference server.
   */
  mockServer?: MockServerOptions
  /**
   * Optional YAML lines to inject under the `display:` section of the
   * generated config.yaml. Used by the interim-message e2e test to toggle
   * `display.interim_assistant_messages`.
   */
  extraDisplayConfig?: string
  /** Additional top-level config.yaml sections for an E2E scenario. */
  extraConfig?: string
  /** Override the mock model's context window for compression scenarios. */
  modelContextLength?: number
  /**
   * Agent+desktop packages to install into the sandbox home before launch
   * (`<from>` is copied to `<HERMES_HOME>/plugins/<name>`). Desktop copies the
   * package's `desktop/` half into `desktop-plugins/<name>` at boot, so a spec
   * can drive a shipped pane without touching the operator's own home.
   */
  seedPlugins?: Array<{ name: string; from: string }>
}

/**
 * Set up a full mock-backend E2E environment:
 *   1. Start the mock inference server
 *   2. Create a sandbox with config.yaml pointing at it
 *   3. Launch the desktop app
 *   4. Return handles for test interaction
 */

export async function setupMockBackend(options: MockBackendOptions = {}): Promise<MockBackendFixture> {
  // 1. Start mock server
  const mock = await startMockServer(options.mockServer)

  // 2. Create sandbox + write config
  const sandbox = createSandbox('mock')
  writeMockProviderConfig(
    sandbox.hermesHome,
    mock.url,
    options.extraDisplayConfig,
    options.extraConfig,
    options.modelContextLength,
  )
  writeEnvFile(sandbox.hermesHome, 'e2e-mock-key', mock.url)

  // 2b. Install any agent+desktop packages the scenario asks for, before boot,
  //     so the gateway loads the agent half and Desktop copies its pane out.
  for (const seed of options.seedPlugins || []) {
    const target = path.join(sandbox.hermesHome, 'plugins', seed.name)
    fs.cpSync(seed.from, target, {
      recursive: true,
      filter: source => !/[/\\](?:__pycache__|\.venv|node_modules|\.git)(?:[/\\]|$)/.test(source)
    })
  }

  // 3. Build env + launch
  const env = buildAppEnv(sandbox)
  const { app, page } = await launchDesktop(env)

  return {
    app,
    page,
    mock,
    mockUrl: mock.url,
    sandbox,
    cleanup: async () => {
      await closeDesktopApp(app, { hermesHome: sandbox.hermesHome, userDataDir: sandbox.userDataDir })
      await mock.close()
      sandbox.cleanup()
    },
  }
}

export interface NoProviderFixture {
  app: ElectronApplication
  page: Page
  sandbox: Sandbox
  cleanup: () => Promise<void>
}

/**
 * Launch the app with no provider configured. The onboarding overlay should
 * appear because there's no inference provider in config.yaml.
 */
export async function setupNoProvider(uiPreferences?: Record<string, string>): Promise<NoProviderFixture> {
  const sandbox = createSandbox('noprovider')
  writeEmptyConfig(sandbox.hermesHome)

  if (uiPreferences) {
    seedUiPreferences(sandbox.hermesHome, uiPreferences)
  }

  const env = buildAppEnv(sandbox)
  const { app, page } = await launchDesktop(env)

  return {
    app,
    page,
    sandbox,
    cleanup: async () => {
      await closeDesktopApp(app, { hermesHome: sandbox.hermesHome, userDataDir: sandbox.userDataDir })
      sandbox.cleanup()
    },
  }
}

export interface DeadBackendFixture {
  app: ElectronApplication
  page: Page
  sandbox: Sandbox
  cleanup: () => Promise<void>
}

export interface DeadBackendOptions {
  /**
   * When true, inject a fake boot error via HERMES_DESKTOP_BOOT_FAKE_ERROR
   * so the backend resolution itself "fails" with a controlled error message.
   * This is the only reliable way to trigger BootFailureOverlay in dev mode
   * (the real backend always resolves via SOURCE_REPO_ROOT).
   */
  fakeError?: boolean
}

/**
 * Launch the app with a provider pointing at a dead endpoint (port 1, which
 * nothing listens on). By default the backend still boots (`hermes serve`
 * starts fine — the dead endpoint only matters at chat time). Pass
 * `{ fakeError: true }` to inject a fake boot failure, triggering the
 * BootFailureOverlay.
 */
export async function setupDeadBackend(options: DeadBackendOptions = {}): Promise<DeadBackendFixture> {
  const sandbox = createSandbox('dead')
  // Same writer the install-e2e harness uses, pointed at a dead endpoint: one
  // shape for "an external OpenAI-compatible provider", never a named 'mock'.
  const deadUrl = 'http://127.0.0.1:1'
  writeMockProviderConfig(sandbox.hermesHome, deadUrl)
  writeEnvFile(sandbox.hermesHome, 'e2e-mock-key', deadUrl)

  const env = buildAppEnv(sandbox, options.fakeError ? { HERMES_DESKTOP_BOOT_FAKE_ERROR: 'Failed to connect to Hermes backend: connection refused' } : {})
  const { app, page } = await launchDesktop(env)

  return {
    app,
    page,
    sandbox,
    cleanup: async () => {
      await closeDesktopApp(app, { hermesHome: sandbox.hermesHome, userDataDir: sandbox.userDataDir })
      sandbox.cleanup()
    },
  }
}

// ─── Packaged-binary fixture ───────────────────────────────────────────

/**
 * Resolve the packaged Electron binary path, per-platform, matching
 * electron-builder's output layout under release/.
 */
function resolvePackagedBinaryPath(): string {
  if (process.platform === 'win32') {
    return path.join(RELEASE_ROOT, 'win-unpacked', 'Hermes.exe')
  }

  if (process.platform === 'darwin') {
    const arch = process.arch === 'arm64' ? 'arm64' : 'x64'

    return path.join(RELEASE_ROOT, `mac-${arch}`, 'Hermes.app', 'Contents', 'MacOS', 'Hermes')
  }

  return path.join(RELEASE_ROOT, 'linux-unpacked', 'hermes')
}

export const PACKAGED_BINARY_PATH = resolvePackagedBinaryPath()

export function packagedBinaryExists(): boolean {
  return fs.existsSync(PACKAGED_BINARY_PATH)
}

export interface PackagedAppFixture {
  app: ElectronApplication
  page: Page
  sandbox: Sandbox
  cleanup: () => Promise<void>
}

/**
 * Launch the *packaged* Electron binary (from `pnpm run pack` →
 * `electron-builder --dir`) with `BOOT_FAKE=1` so it simulates boot
 * progress without spawning a real Hermes backend.
 *
 * Uses the same sandbox isolation (credential stripping, isolated
 * HERMES_HOME + userData, unique app name) as the dev-mode fixtures.
 *
 * Skips if the packaged binary doesn't exist — run `pnpm run pack` first.
 */
export async function setupPackagedApp(): Promise<PackagedAppFixture> {
  if (!packagedBinaryExists()) {
    throw new Error(
      `Built app binary not found: ${PACKAGED_BINARY_PATH}. Run 'pnpm run pack' first.`,
    )
  }

  const sandbox = createSandbox('packaged')

  // Build the sandbox env using the shared helpers, then add the
  // packaged-binary-specific overrides.
  const env = buildAppEnv(sandbox, {
    // Fake boot: simulates progress steps without spawning the real backend.
    HERMES_DESKTOP_BOOT_FAKE: '1',
    HERMES_DESKTOP_BOOT_FAKE_STEP_MS: '120',
  })

  // Clear dev-server + hermes-root overrides — the packaged binary
  // should use its own bundled renderer, not the dev checkout.
  delete (env as Record<string, string | undefined>).HERMES_DESKTOP_DEV_SERVER
  delete (env as Record<string, string | undefined>).HERMES_DESKTOP_HERMES
  delete (env as Record<string, string | undefined>).HERMES_DESKTOP_HERMES_ROOT

  const app = await _electron.launch({
    executablePath: PACKAGED_BINARY_PATH,
    args: ['--disable-gpu', '--no-sandbox'],
    env,
  })

  rememberLaunchedElectronPid(app.process().pid)

  const page = await app.firstWindow()
  installErrorBannerGuard(page)

  return {
    app,
    page,
    sandbox,
    cleanup: async () => {
      await closeDesktopApp(app, { hermesHome: sandbox.hermesHome, userDataDir: sandbox.userDataDir })
      sandbox.cleanup()
    },
  }
}

// ─── Wait helpers ──────────────────────────────────────────────────────

/**
 * If an update-hold overlay is blocking the app (leftover marker / live Hermes
 * holding a checkout the sandbox also probes), take the confirmed Start anyway
 * path so e2e can reach the composer. No-op when the overlay is absent.
 */
/**
 * First-run shared-metrics consent ("Share usage stats?") sits in the status
 * stack as an Approval region and can steal focus from group composers.
 * Decline it so e2e reaches the real UI. Prefer config offer_version settle;
 * this is the UI fallback when a reask still paints.
 */
export async function dismissSharedMetricsConsentIfPresent(page: Page, timeoutMs = 5_000): Promise<boolean> {
  const noThanks = page.getByRole('button', { name: /no thanks/i }).first()
  const share = page.getByRole('button', { name: /share with nous/i }).first()
  const banner = page.getByText(/share usage stats/i).first()

  const visible =
    (await noThanks.isVisible().catch(() => false))
    || (await share.isVisible().catch(() => false))
    || (await banner.isVisible().catch(() => false))

  if (!visible) {
    return false
  }

  if (await noThanks.isVisible().catch(() => false)) {
    await noThanks.click({ timeout: timeoutMs }).catch(() => undefined)
  }

  await banner.waitFor({ state: 'hidden', timeout: timeoutMs }).catch(() => undefined)
  await noThanks.waitFor({ state: 'hidden', timeout: 2_000 }).catch(() => undefined)

  return true
}

/** Select a session/group tab by its title without hitting the nested Close control. */
export async function selectSessionTab(page: Page, title: string | RegExp, timeoutMs = 15_000): Promise<void> {
  const pattern = typeof title === 'string' ? new RegExp(title.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')) : title
  // Session/workspace tabs live in the center tab strip (last tablist). The
  // sidebar also has a Sessions/Bots tablist that must not absorb the click.
  const strip = page.getByRole('tablist').last()
  const tab = strip.getByRole('tab').filter({ hasText: pattern }).first()
  await expect(tab).toBeVisible({ timeout: timeoutMs })

  // Pane tabs activate on pointerdown (not click). Playwright's click fires
  // the full pointer sequence. Aim left of the close control.
  const deadline = Date.now() + timeoutMs

  while (Date.now() < deadline) {
    if ((await tab.getAttribute('aria-selected')) === 'true') {
      return
    }

    const box = await tab.boundingBox()

    if (box) {
      // Leave room for the close button on the right (~16–24px).
      const x = Math.max(4, Math.min(box.width - 28, 20))
      const y = Math.max(2, box.height / 2)
      await tab.click({ position: { x, y }, force: true }).catch(() => undefined)
    } else {
      await tab.click({ force: true }).catch(() => undefined)
    }

    await page.waitForTimeout(250)
  }

  await expect(tab).toHaveAttribute('aria-selected', 'true', { timeout: 1_000 })
}

export async function dismissUpdateHoldIfPresent(page: Page, timeoutMs = 8_000): Promise<boolean> {
  const overlay = page.getByTestId('update-hold-overlay')
  const present = await overlay.isVisible().catch(() => false)

  if (!present) {
    return false
  }

  // Prefer the typed IPC path (no i18n-fragile button labels).
  const viaIpc = await page.evaluate(async () => {
    const api = (window as unknown as {
      hermesDesktop?: {
        updateHold?: {
          startAnyway?: (req: { holdId?: string; confirmed: boolean }) => Promise<{ ok?: boolean } | null>
        }
      }
    }).hermesDesktop?.updateHold

    if (!api?.startAnyway) {
      return false
    }

    const result = await api.startAnyway({ confirmed: true }).catch(() => null)

    return Boolean(result?.ok)
  }).catch(() => false)

  if (viaIpc) {
    await overlay.waitFor({ state: 'hidden', timeout: timeoutMs }).catch(() => undefined)

    return true
  }

  // Fallback: two-step Start anyway UI (ghost → confirm destructive).
  const startAnyway = overlay.getByRole('button').filter({ hasText: /start anyway|anyway/i }).first()

  if (await startAnyway.isVisible().catch(() => false)) {
    await startAnyway.click().catch(() => undefined)
  }

  const confirm = overlay.getByRole('button').filter({ hasText: /start|confirm|continue/i }).last()

  if (await confirm.isVisible().catch(() => false)) {
    await confirm.click().catch(() => undefined)
  }

  await overlay.waitFor({ state: 'hidden', timeout: timeoutMs }).catch(() => undefined)

  return true
}

/** Composer readiness includes hit testing, so boot overlays cannot produce an early pass. */
export async function waitForAppReady(fixture: MockBackendFixture | NoProviderFixture | DeadBackendFixture, timeoutMs = 60_000): Promise<void> {
  const { page, app } = fixture

  // Pin legacy group-chat create/workspace for e2e specs written against
  // Message ${room} + localStorage group-chats (gateway now advertises canonical).
  await page.evaluate(() => {
    ;(window as unknown as { __HERMES_E2E_LEGACY_GROUPS?: boolean }).__HERMES_E2E_LEGACY_GROUPS = true
  }).catch(() => undefined)

  // Clear a blocking update-hold before the composer interactability poll.
  await dismissUpdateHoldIfPresent(page, Math.min(12_000, timeoutMs))
  await dismissSharedMetricsConsentIfPresent(page, Math.min(5_000, timeoutMs))

  await waitForChatReady(page, timeoutMs)
  // Consent can appear after chat ready once the gateway finishes boot.
  await dismissSharedMetricsConsentIfPresent(page, Math.min(5_000, timeoutMs))

  // On Electron 40.x, ready-to-show may never fire (electron/electron#51972)
  // and the window stays hidden even though the DOM is rendered. The main
  // process reveals it anyway — immediately under TEST_WORKER_INDEX, and via
  // wireWindowReveal's post-load fallback in production — but the DOM can be
  // ready before that lands. Poll until the window is actually visible so
  // interactions (click, screenshot) don't hit a hidden surface.
  //
  // Hidden e2e mode deliberately keeps every window off-screen; Playwright
  // still drives the page, so skip the visibility wait there. Default agent
  // runs set HERMES_DESKTOP_E2E_HIDDEN=1 (unset parent still means hidden once
  // launchDesktop mirrors the child env).
  const wantVisible =
    process.env.HERMES_DESKTOP_E2E_HIDDEN === '0'
    || (process.env.HERMES_DESKTOP_E2E_HIDDEN !== undefined && !isDesktopE2eHidden())

  if (app && wantVisible) {
    const deadline = Date.now() + timeoutMs

    while (Date.now() < deadline) {
      const visible = await app.evaluate(({ BrowserWindow }) => {
        const w = BrowserWindow.getAllWindows()[0]

        return w ? w.isVisible() : false
      }).catch(() => false)

      if (visible) {break}
      await page.waitForTimeout(500)
    }
  }
}

/** afterAll: force-kill any Electron trees this worker still owns, then assert 0. */
test.afterAll(async () => {
  assertNoLaunchedElectronsLeft()
})

/**
 * Wait for the onboarding overlay to appear (no provider configured).
 */
export async function waitForOnboarding(page: Page, timeoutMs = 60_000): Promise<void> {
  // The onboarding overlay contains a heading with "Choose your provider"
  // or similar text. We look for any text that indicates the picker.
  await page.waitForFunction(
    () => {
      const root = document.getElementById('root')

      if (!root) {
        return false
      }

      const text = root.textContent ?? ''

      return (
        text.includes('provider') ||
        text.includes('Provider') ||
        text.includes('Choose') ||
        text.includes('API key') ||
        text.includes('Sign in')
      )
    },
    undefined,
    { timeout: timeoutMs },
  )
}

/**
 * Wait for the boot failure overlay to appear.
 */
export async function waitForBootFailure(page: Page, timeoutMs = 60_000): Promise<void> {
  await page.waitForFunction(
    () => {
      // Boot failure is terminal: the backend gave up. The renderer shows
      // either BootFailureOverlay (z-1400, with Retry/Repair buttons) or
      // falls back to the onboarding picker (z-1300) as a recovery path.
      // We wait for the failure dialog itself — the Preparing component may
      // still paint its progress bar (recolored red) underneath the overlay,
      // which is harmless.
      const text = document.body.textContent ?? ''

      // BootFailureOverlay buttons.
      const hasFailureUI =
        text.includes('Retry') ||
        text.includes('Repair') ||
        text.includes('Use local gateway') ||
        text.includes('Connection settings')

      // The error toast / notification that fires on failDesktopBoot().
      const hasErrorToast = text.includes('Desktop boot failed')

      return hasFailureUI || hasErrorToast
    },
    undefined,
    { timeout: timeoutMs },
  )
}

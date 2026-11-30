/**
 * Temple Guard v1: the Guardian panel in the committed hidden-Desktop harness.
 *
 * Real Electron and real `hermes serve`, a sandbox HERMES_HOME, and synthetic
 * sensor events read from a JSON file (TEMPLEGUARD_E2E_EVENTS) — never the
 * operator's live machine. The brain is a loopback Ollama stub with a fake local
 * model whose manifest and GGUF are pinned, so the plain-words explanation comes
 * from a "pinned local model" over 127.0.0.1 and nowhere else.
 *
 * What this proves on screen: the alerts from a test program, a test listener and
 * a test startup file; a second-check verdict per alert; taps that say v2 and only
 * log; "Check the chain" holds, and fails after one row is rewritten on disk.
 */
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import http from 'node:http'
import os from 'node:os'
import path from 'node:path'

import { type MockBackendFixture, setupMockBackend, waitForAppReady } from './fixtures'
import { expect, test } from './test'

const scratch = path.resolve(os.tmpdir())
const scratchOnC = /^[a-z]:/i.test(scratch) && scratch[0].toUpperCase() === 'C'
// The audit log refuses the C: drive, so the default run directory is the
// runner's own temp dir when it sits on another drive, else a neutral scratch
// root (never a named agent's folder). Set TEMPLEGUARD_E2E_ROOT to point it
// elsewhere (CI, another machine).
const S_ROOT = scratchOnC ? 'S:/ForceAgents/_tmp/temple_guard_e2e' : path.join(scratch, 'temple_guard_e2e')

const RUN = process.env.TEMPLEGUARD_E2E_ROOT
  ? path.join(process.env.TEMPLEGUARD_E2E_ROOT, `run-${Date.now()}`)
  : fs.existsSync('S:/')
    ? path.join(S_ROOT, `run-${Date.now()}`)
    : ''

const ROOT = RUN ? path.join(RUN, 'root') : ''
const MODELS = RUN ? path.join(RUN, 'models') : ''
const EVENTS = RUN ? path.join(RUN, 'events.json') : ''
const MODEL = 'tiny:3b'
const NEXT_MODEL = 'tiny:next'

test.skip(
  process.platform !== 'win32' || !RUN,
  'Temple Guard reads Windows only, and its audit log needs a non-C: run directory'
)

let fixture: MockBackendFixture | null = null
let ollama: http.Server | null = null
let ollamaPort = 0
let savedEnv: Record<string, string | undefined> = {}

function unix(p: string): string {
  return p.replace(/\\/g, '/')
}

/**
 * One local model in the shape Ollama keeps it: a manifest naming the GGUF's
 * digest, and a blob whose bytes really hash to that digest. The pin is
 * measured from those bytes, so a fake digest would (rightly) refuse.
 */
function writeModel(name: string, tag: string, body: string): { manifestDigest: string; gguf: string } {
  const gguf = createHash('sha256').update(body).digest('hex')

  const manifest = {
    layers: [{ mediaType: 'application/vnd.ollama.image.model', digest: `sha256:${gguf}`, size: Buffer.byteLength(body) }]
  }

  const manifestPath = path.join(MODELS, 'manifests', 'registry.ollama.ai', 'library', name, tag)
  fs.mkdirSync(path.dirname(manifestPath), { recursive: true })
  const bytes = JSON.stringify(manifest)
  fs.writeFileSync(manifestPath, bytes)
  const blob = path.join(MODELS, 'blobs', `sha256-${gguf}`)
  fs.mkdirSync(path.dirname(blob), { recursive: true })
  fs.writeFileSync(blob, body)

  return { manifestDigest: createHash('sha256').update(bytes).digest('hex'), gguf }
}

/** Phase 1: a quiet machine, so the first scan seeds the baseline. */
function writeQuietEvents(): void {
  fs.writeFileSync(
    EVENTS,
    JSON.stringify({
      processes: [{ pid: 1000, ppid: 0, name: 'explorer.exe', path: 'c:\\windows\\explorer.exe', signer: 'Microsoft' }],
      signers: { 'c:\\windows\\explorer.exe': 'Microsoft' },
      default_signer: 'unsigned'
    })
  )
}

/** Phase 2: the three synthetic events the card names. */
function writeSyntheticEvents(): void {
  const program = 'c:\\users\\sandbox\\downloads\\tg-test-program.exe'
  fs.writeFileSync(
    EVENTS,
    JSON.stringify({
      processes: [
        { pid: 1000, ppid: 0, name: 'explorer.exe', path: 'c:\\windows\\explorer.exe', signer: 'Microsoft' },
        { pid: 4242, ppid: 1000, name: 'tg-test-program.exe', path: program, signer: 'unsigned' }
      ],
      connections: [
        { proto: 'tcp', local_address: '0.0.0.0', local_port: 59821, state: 'LISTEN', pid: 4242, path: program }
      ],
      autostarts: [
        {
          where: 'startup',
          hive: 'user',
          name: 'tg-test-startup.lnk',
          command: program
        }
      ],
      signers: { 'c:\\windows\\explorer.exe': 'Microsoft', [program]: 'unsigned' },
      default_signer: 'unsigned'
    })
  )
}

test.beforeAll(async () => {
  if (!RUN) {
    return
  }

  fs.mkdirSync(path.join(ROOT, 'audit'), { recursive: true })
  fs.mkdirSync(path.join(ROOT, 'state'), { recursive: true })
  const pinned = writeModel('tiny', '3b', 'gguf-bytes')
  // A second local model, so "Offer a pin" has a different pin to show.
  writeModel('tiny', 'next', 'a second local model, different bytes')
  writeQuietEvents()

  // A loopback Ollama: one model, one answer, no network.
  ollama = http.createServer((req, res) => {
    const chunks: Buffer[] = []
    req.on('data', chunk => chunks.push(chunk as Buffer))
    req.on('end', () => {
      const body = JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}')
      const ok = req.url === '/api/generate' && body.model === MODEL
      res.writeHead(ok ? 200 : 404, { 'Content-Type': 'application/json' })
      res.end(
        JSON.stringify({
          response: 'A tiny test program appeared in Downloads, it is not signed, and it also added itself to startup.'
        })
      )
    })
  })
  await new Promise<void>(resolve => ollama!.listen(0, '127.0.0.1', resolve))
  ollamaPort = (ollama!.address() as { port: number }).port

  savedEnv = {
    OLLAMA_MODELS: process.env.OLLAMA_MODELS,
    TEMPLEGUARD_E2E_EVENTS: process.env.TEMPLEGUARD_E2E_EVENTS,
    TEMPLEGUARD_NO_WATCHER: process.env.TEMPLEGUARD_NO_WATCHER
  }
  process.env.OLLAMA_MODELS = MODELS
  process.env.TEMPLEGUARD_E2E_EVENTS = EVENTS
  process.env.TEMPLEGUARD_NO_WATCHER = '1'

  fixture = await setupMockBackend({
    // Install the shipped package into the sandbox home, the way an install
    // does, so the gateway loads its agent half and Desktop copies its pane out.
    seedPlugins: [
      { name: 'temple_guard', from: path.resolve(import.meta.dirname, '..', '..', '..', 'plugins', 'temple_guard') }
    ],
    extraConfig:
      // Agent plugins are opt-in (loader requires `plugins.enabled`), so the
      // spec enables the agent half the way an install does; the desktop half
      // is the decision the spec plays the user for, below.
      'plugins:\n' +
      '  enabled:\n' +
      '    - temple_guard\n' +
      'templeguard:\n' +
      `  root: ${unix(ROOT)}\n` +
      '  watch_enabled: true\n' +
      '  second_check: true\n' +
      '  watched_folders: []\n' +
      `  ollama_url: http://127.0.0.1:${ollamaPort}\n` +
      `  model_pin:\n` +
      `    model: ${MODEL}\n` +
      `    manifest_digest: ${pinned.manifestDigest}\n` +
      `    gguf_sha256: ${pinned.gguf}\n`
  })
})

test.afterAll(async () => {
  if (!RUN) {
    return
  }

  await fixture?.cleanup()
  fixture = null
  await new Promise<void>(resolve => (ollama ? ollama.close(() => resolve()) : resolve()))
  ollama = null
  process.env.OLLAMA_MODELS = savedEnv.OLLAMA_MODELS
  process.env.TEMPLEGUARD_E2E_EVENTS = savedEnv.TEMPLEGUARD_E2E_EVENTS
  process.env.TEMPLEGUARD_NO_WATCHER = savedEnv.TEMPLEGUARD_NO_WATCHER
})

test('Temple Guard panel shows synthetic events, v2 taps, and a chain that holds then breaks', async () => {
  test.setTimeout(420_000)
  const page = fixture!.page

  // The dev renderer occasionally fails a chunk load on the first paint and
  // shows its "Part of the app didn't load" boundary. That is the harness, not
  // Temple Guard, so boot gets exactly one honest retry and then must work.
  const boot = async () => {
    try {
      await waitForAppReady(fixture!, 120_000)
    } catch {
      await page.reload()
      await waitForAppReady(fixture!, 120_000)
    }
  }

  await boot()

  // The shipped agent-plugin door stays INERT until the user turns it on
  // (GHSA-mcfc-hp25-cjv7), so the spec plays the user: record the same decision
  // the Plugins page writes into localStorage, then reload so boot activates the
  // pane. The package itself is installed into the sandbox home by seedPlugins.
  await page.evaluate(() => {
    window.localStorage.setItem('hermes.desktop.pluginDecisions.v2', JSON.stringify({ temple_guard: true }))
  })
  await page.reload()
  await boot()

  await page.getByRole('button', { name: 'Temple Guard' }).first().click({ timeout: 120_000 })
  await expect(page.getByRole('heading', { name: 'Temple Guard' })).toBeVisible({ timeout: 60_000 })

  // First scan on a quiet machine: no alerts, and the panel says so honestly.
  // Wait for the scan to actually finish (the button carries the busy state);
  // the previous text alone can be leftover from before the click.
  const scanOnce = async () => {
    await page.getByRole('button', { name: 'Scan now' }).click({ timeout: 60_000 })
    await expect(page.getByRole('button', { name: 'Scan now' })).toBeEnabled({ timeout: 120_000 })
  }

  await scanOnce()
  await expect(page.getByText('Nothing new since the last look.')).toBeVisible({ timeout: 60_000 })

  // Now the synthetic events appear: a test program, a test listener, a test startup file.
  writeSyntheticEvents()
  await scanOnce()

  await expect(page.getByText(/A new program started: tg-test-program\.exe/)).toBeVisible({ timeout: 90_000 })
  await expect(page.getByText(/opened port 59821/)).toBeVisible()
  await expect(page.getByText(/Something was added to start with Windows: tg-test-startup\.lnk/)).toBeVisible()
  await expect(page.getByText(/^Local model: /).first()).toBeVisible()

  // The pin panel: it reads the pin on disk, then offers a DIFFERENT local model
  // by name. The service measures that model and the panel shows the old and the
  // new hash. Nothing is applied in v1; the pin changes only on a tap (v2), so
  // the fingerprint must still say the pinned model matches.
  await expect(page.getByText(/manifest and GGUF match the pin/)).toBeVisible({ timeout: 30_000 })
  await page.getByLabel('Local model name').fill(NEXT_MODEL)
  await page.getByRole('button', { name: 'Offer a pin' }).click({ timeout: 30_000 })
  await expect(page.getByText(/old [0-9a-f]{4}…[0-9a-f]{4}/)).toBeVisible({ timeout: 30_000 })
  await expect(page.getByText(/new [0-9a-f]{4}…[0-9a-f]{4}/)).toBeVisible({ timeout: 30_000 })
  await expect(page.getByText(/manifest and GGUF match the pin/)).toBeVisible()

  // The deterministic second check answers per alert, and it disagrees here.
  await expect(page.getByText(/Second check: disagrees/).first()).toBeVisible()

  // Taps are drawn, say v2, and only log the intent.
  const quarantine = page.getByRole('button', { name: 'Quarantine (v2)' }).first()
  await quarantine.click({ timeout: 30_000 })
  await expect(page.getByText(/Quarantine is a v2 action/).first()).toBeVisible({ timeout: 30_000 })
  await expect(page.getByText(/nothing ran/i).first()).toBeVisible()

  // Check the chain: it holds.
  await page.getByRole('button', { name: 'Check the chain' }).click({ timeout: 30_000 })
  await expect(page.getByText(/Chain holds:/)).toBeVisible({ timeout: 30_000 })

  // Rewrite one row on disk; the same button now says broken.
  const day = fs
    .readdirSync(path.join(ROOT, 'audit'))
    .filter(name => name.endsWith('.jsonl'))
    .sort()
    .pop()!

  const file = path.join(ROOT, 'audit', day)
  const lines = fs.readFileSync(file, 'utf8').trimEnd().split('\n')
  expect(lines.length).toBeGreaterThan(1)
  const row = JSON.parse(lines[1])
  row.payload.what = 'a row someone rewrote'
  lines[1] = JSON.stringify(row)
  fs.writeFileSync(file, lines.join('\n') + '\n')

  await page.getByRole('button', { name: 'Check the chain' }).click({ timeout: 30_000 })
  await expect(page.getByText(/Chain broken at/)).toBeVisible({ timeout: 30_000 })

  // Proof artifacts for the card: the shot, the chain verdicts, the audit tail.
  fs.mkdirSync(RUN, { recursive: true })
  await page.screenshot({ path: path.join(RUN, 'temple-guard-panel.png'), fullPage: true })
  fs.writeFileSync(
    path.join(RUN, 'proof.json'),
    JSON.stringify(
      {
        ok: true,
        events: ['process', 'port', 'autostart'],
        brain: 'pinned local model over 127.0.0.1',
        second_check: 'disagrees',
        tap: 'logged, nothing ran',
        offer: 'old and new hashes shown, nothing applied',
        chain_before: 'holds',
        chain_after_rewrite: 'broken',
        actions_ran: false,
        root: unix(ROOT)
      },
      null,
      2
    )
  )
})

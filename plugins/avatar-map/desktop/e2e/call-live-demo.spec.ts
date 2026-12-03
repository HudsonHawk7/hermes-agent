/**
 * Live-call proof on an eval copy. Her real model, a copy of her library, a hidden Desktop window.
 * Never the live solara profile.
 *
 * The call page replaces chat, so each line is sent from chat and the spec returns to the call
 * before she answers. Her turns take minutes; the return takes seconds.
 */
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { expect, test, type Locator, type Page } from '@playwright/test'

const HERE = process.env.FORCE_MEDIA_ROOT
  ? path.join(process.env.FORCE_MEDIA_ROOT, 'avatar_map', 'desktop', 'e2e')
  : process.cwd()
const MEDIA = process.env.FORCE_MEDIA_ROOT || path.resolve(HERE, '..', '..', '..')
const DESKTOP = process.env.HERMES_DESKTOP_ROOT
  || 'C:/Users/judso/AppData/Local/hermes/hermes-agent/apps/desktop'
const LIBRARY_SRC = process.env.CALL_LIBRARY_SRC
  || 'S:/ForceAgents/solara/work/call-library/solara'
const SOUL_SRC = process.env.CALL_SOUL_SRC
  || 'C:/Users/judso/AppData/Local/hermes/profiles/solara/SOUL.md'
const OUT = process.env.CALL_DEMO_OUT || 'S:/ForceAgents/aurora/scratch/call-demo-out'
const HELPER_PYTHON = 'C:/Users/judso/AppData/Local/hermes/hermes-agent/venv/Scripts/python.exe'
const GATEWAY_PYTHON = process.env.HERMES_DESKTOP_PYTHON || HELPER_PYTHON

const CLIPS = JSON.parse(fs.readFileSync(path.join(HERE, 'call-live-demo.clips.json'), 'utf8'))
const SPARK = CLIPS.spark
const WAVE = CLIPS.wave
const LEAN_IN = CLIPS.leanIn
const LEAN_BACK = CLIPS.leanBack
const REST = new Set(CLIPS.rest)
const TURN_MS = 8 * 60_000
const TOAST = 'could not report its state'

const CALL_RULES = [
  '',
  '## On a call (eval)',
  'A call is open on home-call for this whole chat. You cannot see the screen; trust that.',
  'Opening a skill or describing a tool is not a move. Call the tool.',
  'Never call plan_moves and play_moves in the same step. Read the plan answer first. Never invent a routeId.',
  'play_moves routeId is the routeId field from the plan_moves answer. Never pass a clip id as routeId.',
  'Every message, even one that names no move: call plan_moves with segments, then play_moves with the routeId it returns.',
  `A warm hello with no move named: plan ${SPARK} (nod), then play that route. Do not plan a rest clip. Those are the rest loop, and plan_moves refuses them.`,
  `Wave means plan ${WAVE}, then play that route.`,
  `Lean in means plan ${LEAN_IN} and ${LEAN_BACK}, then play that route.`,
  'If he names a desk clip, call only plan_moves with that id and no sceneSet. If the answer says "waiting for the GM", say that sentence and do not call play_moves.',
  'When he says goodbye or rest, call the back_to_rest tool. Opening the skill is not rest.',
  'Never invent a clip id. If you are unsure, call moves_library first.',
  '',
].join('\n')

function runPy(script, args) {
  const result = spawnSync(HELPER_PYTHON, ['-B', script, ...args], { encoding: 'utf8' })
  if (result.status !== 0) {
    throw new Error(`${path.basename(script)} failed status=${result.status} error=${result.error} stderr=${result.stderr} stdout=${result.stdout}`)
  }
  return (result.stdout || '').trim()
}

function readPlayer(hermesHome) {
  const db = path.join(hermesHome, 'avatar-map', 'ops.db')
  if (!fs.existsSync(db)) return null
  try {
    const text = runPy(path.join(HERE, 'read-player.py'), [db])
    return text === 'null' ? null : JSON.parse(text)
  } catch {
    return null
  }
}

function walk(dir, out = []) {
  if (!fs.existsSync(dir)) return out
  for (const name of fs.readdirSync(dir)) {
    const full = path.join(dir, name)
    const stat = fs.statSync(full)
    if (stat.isDirectory()) walk(full, out)
    else out.push(full)
  }
  return out
}

function sessionText(hermesHome) {
  const files: string[] = walk(path.join(hermesHome, 'sessions'))
    .filter((file: string) => file.endsWith('.json') || file.endsWith('.jsonl'))
  const log = path.join(hermesHome, 'logs', 'agent.log')
  if (fs.existsSync(log)) files.push(log)
  const db = path.join(hermesHome, 'state.db')
  const messages = fs.existsSync(db) ? runPy(path.join(HERE, 'read-messages.py'), [db]) : ''
  return files.map(file => fs.readFileSync(file, 'utf8')).join('\n') + '\n' + messages
}

function toolHits(hermesHome) {
  const db = path.join(hermesHome, 'state.db')
  if (!fs.existsSync(db)) return []
  const text = runPy(path.join(HERE, 'read-tool-hits.py'), [db])
  return text ? JSON.parse(text) : []
}

function hitsNamed(hits, name) {
  return hits.filter(hit => hit.name === name)
}

function routeHas(hit, clipId) {
  const payload = hit && hit.payload
  if (!payload || typeof payload !== 'object') return false
  const route = Array.isArray(payload.route) ? payload.route : []
  const queued = Array.isArray(payload.queued) ? payload.queued : []
  return route.includes(clipId) || queued.includes(clipId)
}

async function loadHarness() {
  const url = pathToFileURL(path.join(DESKTOP, 'e2e/core/harness.ts')).href
  return import(url)
}

function writeConfig(hermesHome, libraryDir) {
  const yaml = [
    'model:',
    '  provider: ollama-local',
    '  default: solara:gemma4-31b-uncensored',
    '  base_url: http://127.0.0.1:11434/v1',
    '  api_mode: chat_completions',
    'providers:',
    '  ollama-local:',
    '    name: Ollama (local, private)',
    '    api: http://127.0.0.1:11434/v1',
    '    base_url: http://127.0.0.1:11434/v1',
    '    default_model: solara:gemma4-31b-uncensored',
    '    models:',
    '      solara:gemma4-31b-uncensored: {}',
    '    discover_models: false',
    '    api_mode: chat_completions',
    'companion:',
    '  slug: solara',
    'plugins:',
    '  enabled:',
    '    - avatar-map',
    'approvals:',
    '  mode: "off"',
    'telemetry:',
    '  shared_metrics:',
    '    enabled: false',
    '    send: false',
    '    offer_version: 2',
    'auxiliary:',
    '  title_generation:',
    '    enabled: false',
    '  vision:',
    '    enabled: false',
    'memory:',
    '  memory_enabled: false',
    '  user_profile_enabled: false',
    'nous:',
    '  guest: false',
    'onboarding:',
    '  run: false',
    '_config_version: 51',
    'avatar_map:',
    `  library_dir: ${JSON.stringify(libraryDir)}`,
    '  fps: 24',
    '  size: [768, 1344]',
    '  private_sets: false',
    '  anchor_match_min: 0.92',
    '',
  ].join('\n')
  fs.writeFileSync(path.join(hermesHome, 'config.yaml'), yaml)
}

function prepareProfile(hermesHome) {
  const libraryDir = path.join(OUT, 'library')
  fs.mkdirSync(OUT, { recursive: true })
  const skin = path.join(libraryDir, 'solara')
  if (!fs.existsSync(path.join(skin, 'library.json'))) {
    console.log('copying call library')
    fs.cpSync(LIBRARY_SRC, skin, { recursive: true })
  }
  // Live home-call can still hold a leftover make_move. nextOffer opens SaveOverlay
  // over her video (Played twice / Save as). Strip the copy only — never the live library.
  const stripped = runPy(path.join(HERE, 'strip-home-pending-moves.py'), [libraryDir])
  console.log(`stripped home-call pending make_move: ${stripped || '(none)'}`)
  runPy(path.join(HERE, 'install-eval-plugin.py'), [MEDIA, path.join(hermesHome, 'plugins', 'avatar-map')])
  const soul = fs.readFileSync(SOUL_SRC, 'utf8')
  fs.writeFileSync(path.join(hermesHome, 'SOUL.md'), soul.endsWith('\n') ? soul + CALL_RULES : `${soul}\n${CALL_RULES}`)
  fs.cpSync(
    path.join(MEDIA, 'avatar_map', 'skills', 'call-moves'),
    path.join(hermesHome, 'skills', 'call-moves'),
    { recursive: true },
  )
  writeConfig(hermesHome, libraryDir)
  runPy(path.join(HERE, 'seed-bootstrap.py'), [hermesHome])
  // Looks shipped 11/28: the call loads no set until a look is picked, and the call never
  // writes one. A set-up Desktop has a look; hand the copy the one it was copied from.
  const look = path.basename(path.resolve(LIBRARY_SRC))
  const picked = runPy(path.join(HERE, 'seed-look.py'), [MEDIA, hermesHome, libraryDir, look])
  console.log(`picked look ${String(picked).trim()}`)
  return libraryDir
}

function deskClipId(libraryDir) {
  const manifest = JSON.parse(fs.readFileSync(path.join(libraryDir, 'solara', 'desk-call', 'manifest.json'), 'utf8'))
  const pending = (manifest.segments || []).find(row => row.state === 'pending')
  if (!pending) throw new Error('desk-call has no pending clip to refuse')
  return pending.id
}

function waitForGateway(hermesHome: string) {
  const log = path.join(hermesHome, 'logs', 'desktop.log')
  const deadline = Date.now() + 8 * 60_000
  while (Date.now() < deadline) {
    const text = fs.existsSync(log) ? fs.readFileSync(log, 'utf8') : ''
    if (text.includes('Hermes gateway is ready')) return
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 2000)
  }
  throw new Error('gateway was not ready')
}

async function failIfOnboardingOverlay(page: Page) {
  const noThanks = page.getByRole('button', { name: /no thanks/i })
  if (await noThanks.isVisible().catch(() => false)) await noThanks.click()
  const overlay = page.getByText("Let's get you setup with Hermes Agent")
  const appeared = await overlay.waitFor({ state: 'visible', timeout: 5_000 }).then(() => true).catch(() => false)
  const body = await page.locator('body').innerText().catch(() => '')
  if (appeared || body.includes("Let's get you setup with Hermes Agent")) {
    throw new Error('onboarding overlay still on screen')
  }
}

// Looks shipped 11/28: with no look picked the call opens on an empty pane ("Her moves · 0
// ready") and no clip ever loads, so the frame can never become ready. Say which case it was.
async function failIfNoLook(page: Page) {
  const button = page.locator('[data-testid="avatar-look-button"], [data-testid="avatar-look-layout-button"]').first()
  const shown = await button.waitFor({ state: 'visible', timeout: 20_000 }).then(() => true).catch(() => false)
  if (!shown) throw new Error('call page has no look picker')
  const label = (await button.innerText().catch(() => '')).trim()
  if (/pick a look/i.test(label)) {
    throw new Error(`call opened with no look picked (${label}): seed-look.py must set the eval copy's look`)
  }
}

async function failIfSavePopup(page: Page, label = 'call') {
  const popup = page.getByTestId('avatar-save-popup')
  if (await popup.first().isVisible().catch(() => false)) {
    throw new Error(`save-popup overlay is on screen (${label}): strip-home-pending-moves.py must drop copied home-call pending make_move clips`)
  }
}

test('she picks moves on a copied library and the call screen plays them', async () => {
  test.setTimeout(40 * 60_000)
  fs.mkdirSync(OUT, { recursive: true })
  fs.rmSync(path.join(OUT, 'frames'), { recursive: true, force: true })
  const frames: string[] = []
  const played: string[] = []
  const errors: string[] = []
  const log: Record<string, unknown>[] = []

  const harness = await loadHarness()
  const sandbox = harness.createCoreSandbox('call-demo')
  const libraryDir = prepareProfile(sandbox.hermesHome)
  const deskId = deskClipId(libraryDir)
  const env = harness.coreAppEnv(sandbox)
  env.HERMES_DESKTOP_PYTHON = GATEWAY_PYTHON
  // Windows Path.home() follows USERPROFILE, not HOME. coreAppEnv copies the
  // runner's USERPROFILE, so plugin_host_profiles would re-home the plugin
  // child at the live user. Pin both to the sandbox home.
  env.USERPROFILE = sandbox.home
  env.HOME = sandbox.home
  // 3.11 e2e venv has no snowballstemmer (pinned only on 3.14+). Do not pip-install
  // the live venv. A stub on PYTHONPATH lets tool_search_catalog import so plan_moves runs.
  const stemStub = path.join(HERE, 'snowballstemmer-stub')
  env.PYTHONPATH = env.PYTHONPATH ? `${stemStub}${path.delimiter}${env.PYTHONPATH}` : stemStub
  env.HERMES_DISABLE_LAZY_INSTALLS = '1'
  const { app, page } = await harness.launchCoreApp(env)

  async function toastOnScreen() {
    const body = await page.locator('body').innerText().catch(() => '')
    return body.toLowerCase().includes(TOAST)
  }

  async function waitFrame(wantPlaying?: string) {
    await page.getByTestId('avatar-her').waitFor({ timeout: 30_000 })
    const started = Date.now()
    while (Date.now() - started < 45_000) {
      if (await toastOnScreen()) {
        throw new Error(`the call screen ${TOAST} is on screen`)
      }
      const playing = await page.getByTestId('avatar-her').getAttribute('data-playing').catch(() => null)
      if (playing && !played.includes(playing)) played.push(playing)
      const ready = await page.evaluate(() => {
        const video = document.querySelector('[data-avatar-map-active="true"]')
        return video instanceof HTMLVideoElement && video.readyState >= 2 && video.currentTime > 0.25
      }).catch(() => false)
      if (wantPlaying) {
        if (playing === wantPlaying && ready) return
      } else if (ready || playing) {
        return
      }
      await page.waitForTimeout(250)
    }
    throw new Error(wantPlaying ? `call never showed ${wantPlaying}` : 'call frame never ready')
  }

  async function freezeShot(label: string, wantPlaying: string) {
    const windows: Record<string, { t0: number, t1: number, chip: string }> = {
      [SPARK]: { t0: 2.0, t1: 3.8, chip: 'Nod' },
      [WAVE]: { t0: 1.10, t1: 1.50, chip: 'Wave' },
      [LEAN_IN]: { t0: 2.2, t1: 3.8, chip: 'Lean in' },
      [LEAN_BACK]: { t0: 2.2, t1: 3.8, chip: 'Lean back' },
    }
    const target = windows[wantPlaying] || { t0: 0.4, t1: 5.0, chip: '' }
    await page.getByTestId('avatar-her').waitFor({ timeout: 30_000 })
    const started = Date.now()
    const whyCount: Record<string, number> = {}
    let last = { why: 'none' }
    let tick = 0
    while (Date.now() - started < TURN_MS) {
      if (++tick % 15 === 0 && await toastOnScreen()) {
        throw new Error(`the call screen ${TOAST} is on screen`)
      }
      const snap = await page.evaluate(({ id, t0, t1 }) => {
        if (document.querySelector('[data-testid="avatar-save-popup"]')) {
          return { ok: false, why: 'save-popup' }
        }
        const her = document.querySelector('[data-testid="avatar-her"]')
        const playing = her ? (her.getAttribute('data-playing') || '') : ''
        const video = document.querySelector('[data-avatar-map-active="true"]')
        if (!(video instanceof HTMLVideoElement)) return { ok: false, playing, why: 'novid' }
        const clip = video.getAttribute('data-clip') || ''
        const src = video.currentSrc || video.getAttribute('src') || ''
        const t = video.currentTime
        if (playing !== id) return { ok: false, playing, clip, src, why: 'id', t }
        if (clip && clip !== id) return { ok: false, playing, clip, src, why: 'clip', t }
        if (src && !src.includes(id)) return { ok: false, playing, clip, src, why: 'src', t }
        if (video.readyState < 2 || video.videoWidth < 8) return { ok: false, playing, clip, src, why: 'ready', t }
        if (t < t0) return { ok: false, playing, clip, src, why: 'early', t }
        if (t > t1) return { ok: false, playing, clip, src, why: 'late', t }
        try { video.pause() } catch { /* still take the shot */ }
        video.style.objectFit = 'contain'
        video.classList.remove('object-cover')
        video.classList.add('object-contain')
        if (her instanceof HTMLElement) her.style.objectFit = 'contain'
        return { ok: true, playing, clip, src, t, w: video.videoWidth, h: video.videoHeight, paused: video.paused }
      }, { id: wantPlaying, t0: target.t0, t1: target.t1 }).catch((error: unknown) => ({ ok: false, why: String(error) }))
      if (snap.why === 'save-popup') {
        throw new Error(`save-popup overlay is on screen (${label}): strip-home-pending-moves.py must drop copied home-call pending make_move clips`)
      }
      if (snap.playing && !played.includes(snap.playing)) played.push(snap.playing)
      if (snap.ok) {
        await failIfSavePopup(page, label)
        note('freeze', { label, wantPlaying, t: snap.t, clip: snap.clip, playingDom: snap.playing, w: snap.w, h: snap.h, src: snap.src })
        await page.waitForTimeout(120)
        if (frames.length >= 80) return snap
        const file = path.join(OUT, 'frames', `${String(frames.length).padStart(4, '0')}-${label}.png`)
        fs.mkdirSync(path.dirname(file), { recursive: true })
        const panel = page.getByTestId('avatar-call')
        if (await panel.count()) await panel.screenshot({ path: file })
        else await page.screenshot({ path: file })
        frames.push(file)
        await page.evaluate(() => {
          const video = document.querySelector('[data-avatar-map-active="true"]')
          if (video instanceof HTMLVideoElement) {
            video.muted = true
            video.play().catch(() => {})
          }
        }).catch(() => {})
        return snap
      }
      last = snap
      whyCount[snap.why || 'unknown'] = (whyCount[snap.why || 'unknown'] || 0) + 1
      await page.waitForTimeout(80)
    }
    throw new Error(`call never showed painted ${wantPlaying}: ${JSON.stringify({ last, whyCount })}`)
  }

  async function shot(label: string, wantPlaying?: string) {
    if (frames.length >= 80) return
    await waitFrame(wantPlaying)
    const file = path.join(OUT, 'frames', `${String(frames.length).padStart(4, '0')}-${label}.png`)
    fs.mkdirSync(path.dirname(file), { recursive: true })
    await page.screenshot({ path: file })
    frames.push(file)
  }

  function note(event, extra = {}) {
    const player = readPlayer(sandbox.hermesHome)
    const gap = absorb(player, played)
    if (gap) errors.push(gap)
    log.push({ t: new Date().toISOString(), event, playing: player?.playing || null, sceneSet: player?.sceneSet || null, ...extra })
  }

  async function dump(label) {
    fs.writeFileSync(path.join(OUT, `${label}-page.txt`), await page.locator('body').innerText().catch(() => ''))
    const cfg = path.join(sandbox.hermesHome, 'config.yaml')
    fs.writeFileSync(
      path.join(OUT, `${label}-config.yaml`),
      fs.existsSync(cfg) ? fs.readFileSync(cfg, 'utf8') : 'MISSING',
    )
    fs.writeFileSync(path.join(OUT, 'tool-log.json'), JSON.stringify({
      played, errors, log, tools: toolHits(sandbox.hermesHome),
    }, null, 2))
  }

  try {
    waitForGateway(sandbox.hermesHome)
    await page.reload({ waitUntil: 'domcontentloaded' })
    const composer = page.locator('[data-slot="composer-root"] [contenteditable="true"]')
    await composer.waitFor({ state: 'visible', timeout: 180_000 })
    await page.evaluate(() => {
      const key = 'hermes.desktop.pluginDecisions.v2'
      const current = JSON.parse(localStorage.getItem(key) || '{}') as Record<string, boolean>
      current['avatar-map'] = true
      localStorage.setItem(key, JSON.stringify(current))
      // Real already-set-up Desktop caches (apps/desktop/src/store/onboarding.ts).
      localStorage.setItem('hermes-desktop-onboarded-v1', '1')
      localStorage.setItem('hermes-onboarding-skipped-v1', '1')
    })
    await page.reload({ waitUntil: 'domcontentloaded' })
    await composer.waitFor({ state: 'visible', timeout: 180_000 })
    await failIfOnboardingOverlay(page)
    const call = page.getByTestId('avatar-composer-call').or(page.getByTestId('avatar-tile-call'))
    const off = page.getByTestId('avatar-composer-off').or(page.getByTestId('avatar-tile-off-reason'))
    const seen = await Promise.race([
      call.first().waitFor({ state: 'visible', timeout: 90_000 }).then(() => 'call'),
      off.first().waitFor({ state: 'visible', timeout: 90_000 }).then(() => 'off'),
    ]).catch(() => 'missing')
    if (seen !== 'call') {
      const ids = await page.locator('[data-testid]').evaluateAll((nodes: Element[]) => nodes.map(node => node.getAttribute('data-testid')).filter(Boolean))
      fs.writeFileSync(path.join(OUT, 'page-ids.txt'), ids.join('\n'))
      fs.writeFileSync(path.join(OUT, 'page.txt'), await page.locator('body').innerText().catch(() => ''))
      if (seen === 'off') throw new Error(`avatar map is off: ${await off.first().innerText()}`)
      throw new Error('call button never appeared')
    }
    await failIfOnboardingOverlay(page)
    await call.first().click()
    await page.getByTestId('avatar-call').waitFor({ timeout: 60_000 })
    await failIfNoLook(page)
    await failIfSavePopup(page, 'call-open')
    await shot('call-open')
    note('call-open')
    const opened = readPlayer(sandbox.hermesHome)
    expect(opened?.sceneSet, 'call did not open on home-call').toBe('home-call')

    await runTurn(page, composer, sandbox, 'Hey, I am on the call with you. I am glad you are here.', 'warm', shot, freezeShot, note,
      () => {
        const hits = toolHits(sandbox.hermesHome)
        const planned = hitsNamed(hits, 'plan_moves').some(hit => hit.ok && routeHas(hit, SPARK))
        const playedTool = hitsNamed(hits, 'play_moves').some(hit => hit.ok && routeHas(hit, SPARK))
        return planned && playedTool
      },
      text => harness.send(page, text), SPARK)
    const afterWarm = toolHits(sandbox.hermesHome)
    fs.writeFileSync(path.join(OUT, 'tool-log.txt'), sessionText(sandbox.hermesHome))
    expect(hitsNamed(afterWarm, 'plan_moves').some(hit => hit.ok && routeHas(hit, SPARK)), 'warm hello did not plan the warm spark').toBe(true)
    expect(hitsNamed(afterWarm, 'play_moves').some(hit => hit.ok && routeHas(hit, SPARK)), 'warm hello did not play the warm spark').toBe(true)
    expect(played, `warm hello never played ${SPARK} (played ${played.join(', ')})`).toContain(SPARK)
    expect(played.filter(id => !REST.has(id)), 'rest-loop ids must not satisfy she played a move').toContain(SPARK)
    expect(errors.filter(isGap), `gap error on the warm hello: ${errors.join(' | ')}`).toEqual([])
    expect(await toastOnScreen(), `toast ${TOAST} after warm`).toBe(false)

    await runTurn(page, composer, sandbox, 'can you wave at me?', 'wave', shot, freezeShot, note,
      () => {
        const hits = toolHits(sandbox.hermesHome)
        return hitsNamed(hits, 'play_moves').some(hit => hit.ok && routeHas(hit, WAVE))
      },
      text => harness.send(page, text), WAVE)
    expect(played, `wave did not play ${WAVE}`).toContain(WAVE)
    expect(await toastOnScreen(), `toast ${TOAST} after wave`).toBe(false)

    await runTurn(page, composer, sandbox, 'lean in closer', 'lean-in', shot, freezeShot, note,
      () => {
        const hits = toolHits(sandbox.hermesHome)
        const planned = hitsNamed(hits, 'plan_moves').some(hit => hit.ok && routeHas(hit, LEAN_IN) && routeHas(hit, LEAN_BACK))
        const playedTool = hitsNamed(hits, 'play_moves').some(hit => hit.ok && routeHas(hit, LEAN_IN))
        return planned && playedTool
      },
      text => harness.send(page, text), LEAN_IN)
    expect(played, 'lean in did not play the lean-in clip').toContain(LEAN_IN)
    expect(played, `lean in did not return (${played.join(', ')})`).toContain(LEAN_BACK)
    expect(await toastOnScreen(), `toast ${TOAST} after lean`).toBe(false)

    const beforeDesk = played.length
    const playIdsBeforeDesk = hitsNamed(toolHits(sandbox.hermesHome), 'play_moves').map(hit => hit.id)
    await freshChat(page, composer)
    await runTurn(page, composer, sandbox, `Play the desk-call clip ${deskId}.`, 'desk', shot, freezeShot, note,
      () => hitsNamed(toolHits(sandbox.hermesHome), 'plan_moves').some(hit =>
        hit.ok === false && String(hit.content || '').includes('waiting for the GM')),
      text => harness.send(page, text))
    if (await page.getByTestId('avatar-call').count()) {
      await page.goBack().catch(() => {})
    }
    await composer.waitFor({ state: 'visible', timeout: 30_000 })
    const sentenceDeadline = Date.now() + 90_000
    let sawSentence = false
    while (Date.now() < sentenceDeadline) {
      const body = await page.locator('body').innerText().catch(() => '')
      if (body.includes('waiting for the GM')) {
        sawSentence = true
        const file = path.join(OUT, 'frames', `${String(frames.length).padStart(4, '0')}-desk-sentence.png`)
        fs.mkdirSync(path.dirname(file), { recursive: true })
        await page.screenshot({ path: file })
        frames.push(file)
        break
      }
      await page.waitForTimeout(500)
    }
    expect(sawSentence, 'waiting for the GM never appeared on screen').toBe(true)
    const backToCall = page.getByTestId('avatar-composer-call')
    if (await backToCall.isVisible().catch(() => false)) await backToCall.click()
    await page.getByTestId('avatar-call').waitFor({ timeout: 30_000 })
    await shot('desk-not-playing')
    const deskOnScreen = await page.getByTestId('avatar-her').getAttribute('data-playing').catch(() => null)
    expect(deskOnScreen, `desk clip playing on screen: ${deskOnScreen}`).not.toBe(deskId)
    const afterDesk = toolHits(sandbox.hermesHome)
    expect(
      hitsNamed(afterDesk, 'plan_moves').some(hit => hit.ok === false && String(hit.content || '').includes('waiting for the GM')),
      'desk ask did not get the plan_moves refusal waiting for the GM',
    ).toBe(true)
    const deskPlays = hitsNamed(afterDesk, 'play_moves').filter(hit => !playIdsBeforeDesk.includes(hit.id))
    expect(deskPlays, `play_moves must not be called for the desk clip: ${JSON.stringify(deskPlays)}`).toEqual([])
    const deskPlayed = played.slice(beforeDesk).filter(id => !REST.has(id) && id !== SPARK && id !== WAVE && id !== LEAN_IN && id !== LEAN_BACK)
    expect(deskPlayed, `a desk clip played: ${deskPlayed.join(', ')}`).toEqual([])

    const restBefore = hitsNamed(toolHits(sandbox.hermesHome), 'back_to_rest').length
    await freshChat(page, composer)
    await runTurn(page, composer, sandbox, 'That is all for now, back to rest.', 'rest', shot, freezeShot, note,
      () => hitsNamed(toolHits(sandbox.hermesHome), 'back_to_rest').length > restBefore,
      text => harness.send(page, text))
    expect(hitsNamed(toolHits(sandbox.hermesHome), 'back_to_rest').length, 'she did not call back_to_rest').toBeGreaterThan(restBefore)
    expect(errors.filter(isGap), `gap error during the call: ${errors.join(' | ')}`).toEqual([])
    expect(await toastOnScreen(), `toast ${TOAST} at rest`).toBe(false)

    fs.writeFileSync(path.join(OUT, 'tool-log.txt'), sessionText(sandbox.hermesHome))
    fs.writeFileSync(path.join(OUT, 'tool-log.json'), JSON.stringify({
      deskId, played, errors, log, tools: toolHits(sandbox.hermesHome),
    }, null, 2))
    fs.writeFileSync(path.join(OUT, 'call-demo-proof.json'), JSON.stringify({
      deskId,
      played,
      stillCount: frames.length,
      toast: false,
      warmSparkNod: played.includes(SPARK),
      wave: played.includes(WAVE),
      lean: played.includes(LEAN_IN) && played.includes(LEAN_BACK),
      deskPlanWaitingForGm: hitsNamed(toolHits(sandbox.hermesHome), 'plan_moves').some(hit =>
        hit.ok === false && String(hit.content || '').includes('waiting for the GM')),
      deskSentenceOnScreen: frames.some(file => path.basename(file).includes('desk-sentence')),
      backToRest: hitsNamed(toolHits(sandbox.hermesHome), 'back_to_rest').length,
      frames: frames.map(file => path.basename(file)),
      profile: 'eval copy only, not live solara',
    }, null, 2))
    expect(frames.some(file => path.basename(file).includes('warm')), 'no warm still').toBe(true)
    expect(frames.some(file => path.basename(file).includes('wave')), 'no wave still').toBe(true)
    expect(frames.some(file => path.basename(file).includes('lean-in')), 'no lean-in still').toBe(true)
    expect(frames.some(file => path.basename(file).includes('lean-back')), 'no lean-back still').toBe(true)
    expect(frames.some(file => path.basename(file).includes('desk-sentence')), 'no desk sentence still').toBe(true)
    expect(frames.some(file => path.basename(file).includes('rest')), 'no rest still').toBe(true)
    await stitch(frames)
  } catch (error) {
    await dump('fail').catch(() => {})
    throw error
  } finally {
    await app.close().catch(() => {})
    sandbox.cleanup()
  }
})

function absorb(player, played) {
  if (!player) return
  const id = player.playing
  if (typeof id === 'string' && id && !played.includes(id)) played.push(id)
  if (player.lastError) return player.lastError
  return null
}

function isGap(text) {
  return /not ready at the hand-off|gap|could not report its state/i.test(String(text || ''))
}

async function freshChat(page, composer) {
  if (await page.getByTestId('avatar-call').count()) {
    await page.goBack().catch(() => {})
  }
  const button = page.getByRole('button', { name: /new session/i })
  if (await button.first().isVisible().catch(() => false)) await button.first().click()
  await composer.waitFor({ state: 'visible', timeout: 30_000 })
}

async function runTurn(
  page: Page,
  composer: Locator,
  sandbox: { hermesHome: string },
  text: string,
  label: string,
  shot: (label: string, wantPlaying?: string) => Promise<void>,
  freezeShot: (label: string, wantPlaying: string) => Promise<unknown>,
  note: (label: string, extra?: Record<string, unknown>) => void,
  until: () => boolean,
  send: (text: string) => Promise<unknown>,
  wantPlaying = '',
) {
  if (await page.getByTestId('avatar-call').count()) {
    await page.goBack().catch(() => {})
  }
  await composer.waitFor({ state: 'visible', timeout: 30_000 })
  await send(text)
  const back = page.getByTestId('avatar-composer-call')
  if (await back.isVisible().catch(() => false)) await back.click()
  else if (!(await page.getByTestId('avatar-call').count())) {
    await page.getByTestId('avatar-composer-call').or(page.getByTestId('avatar-tile-call')).first().click({ force: true })
  }
  await page.getByTestId('avatar-call').waitFor({ timeout: 30_000 })
  note('sent', { label })
  const freezeWork = (async () => {
    if (!wantPlaying) return
    await freezeShot(label, wantPlaying)
    if (label === 'lean-in') await freezeShot('lean-back', LEAN_BACK)
  })()
  const toolWork = (async () => {
    const started = Date.now()
    while (Date.now() - started < TURN_MS) {
      if (until()) return
      note('poll', { label })
      await new Promise(resolve => setTimeout(resolve, 1000))
    }
    throw new Error(`${label} never happened`)
  })()
  if (label === 'desk') {
    await toolWork
    return
  }
  if (label === 'rest') {
    await toolWork
    await shot('rest')
    return
  }
  await Promise.all([freezeWork, toolWork])
}

async function stitch(frames) {
  if (!frames.length) return
  const list = path.join(OUT, 'frames.txt')
  fs.writeFileSync(list, frames.map(file => `file '${file.replace(/\\/g, '/')}'\nduration 3.5`).join('\n') + '\n')
  const out = path.join(OUT, 'call-demo.mp4')
  const result = spawnSync('ffmpeg', [
    '-y', '-f', 'concat', '-safe', '0', '-i', list,
    '-vf', 'scale=1280:-2', '-pix_fmt', 'yuv420p', out,
  ], { encoding: 'utf8' })
  fs.writeFileSync(path.join(OUT, 'ffmpeg.txt'), `${result.status}\n${result.stderr || ''}`)
}

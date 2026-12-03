// The bundle Hermes loads is exactly what the sources say, and it goes through the same door Hermes uses:
// an import allowlist (runtime-loader.ts:333-359), then import() of a base-less module URL (:367-420) — here a
// data: URL, which like Hermes's blob: URL has no base, so a relative import would fail the same way.
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { test } from 'node:test'
import { pathToFileURL, fileURLToPath } from 'node:url'

import { build, bundle, lf } from '../build.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const PLUGIN = join(HERE, '..', 'plugin.js')
const ALLOWED = ['@hermes/plugin-sdk', 'react', 'react/jsx-runtime']

// Hermes's unsupportedImports(), in miniature: every import specifier in CODE must be on the allowlist.
function importSpecifiers(source) {
  return [...source.matchAll(/(?:from\s*|import\s*\(\s*|import\s+)(['"])([^'"]+)\1/g)].map(m => m[2])
}

test('export async function is stripped, so the bundle has no export keyword', () => {
  const source = 'export async function x() { return 1 }\n'
  const out = bundle([['x.mjs', source]])
  assert.doesNotMatch(out, /\bexport\b/, 'export async function leaked into the bundle')
  assert.match(out, /async function x\(/)
})

test('named exports are stripped and export default is kept', () => {
  const source = [
    'export function f() { return 1 }',
    'export const c = 1',
    'export let l = 2',
    'export class C {}',
    "export default { id: 'x' }",
    ''
  ].join('\n')
  const out = bundle([['x.mjs', source]])
  assert.match(out, /^function f\(/m)
  assert.match(out, /^const c = 1/m)
  assert.match(out, /^let l = 2/m)
  assert.match(out, /^class C/m)
  assert.match(out, /^export default \{ id: 'x' \}/m)
  assert.doesNotMatch(out, /^export (?!default\b)/m)
})

test('the committed plugin.js equals a fresh build of the sources', () => {
  assert.equal(lf(readFileSync(PLUGIN, 'utf8')), build(), 'plugin.js is stale: run node build.mjs')
})

test('a checkout with CRLF line endings builds the same bundle', () => {
  const source = "import { host } from '@hermes/plugin-sdk'\nexport const a = 1\nexport default { id: 'x' }\n"
  assert.equal(bundle([['x.mjs', source.replace(/\n/g, '\r\n')]]), bundle([['x.mjs', source]]))
})

test('the bundle imports only what Hermes allows, and nothing relative', () => {
  const specs = importSpecifiers(readFileSync(PLUGIN, 'utf8'))
  assert.ok(specs.length > 0)
  for (const spec of specs) {
    assert.ok(ALLOWED.includes(spec), `${spec} would be refused by the runtime loader`)
  }
})

test('the bundler refuses an import the loader would refuse', () => {
  assert.throws(() => bundle([['x.mjs', "import fs from 'node:fs'\nexport const a = 1\n"]]), /not allowed/)
})

test('the bundle loads through a base-less module URL with the SDK stubbed, the way Hermes imports a plugin', async () => {
  const folder = mkdtempSync(join(tmpdir(), 'avatar-map-loader-'))
  try {
    const calls = []
    const sdk = join(folder, 'sdk.mjs')
    writeFileSync(sdk, [
      'export const host = { navigate: () => {}, openSession: async () => {}, state: { focusedSessionProfile: { get: () => "probe" }, busy: { get: () => false }, focusedStoredSessionId: { get: () => null } } }',
      'export const Popover = () => null', 'export const PopoverContent = () => null', 'export const PopoverTrigger = () => null',
      'export const atom = value => ({ value, get() { return this.value }, set(v) { this.value = v }, listen() { return () => {} }, subscribe() { return () => {} } })',
      'export const useValue = a => a.get()',
      'export const cn = (...parts) => parts.filter(Boolean).join(" ")',
      'export const Button = () => null', 'export const Codicon = () => null', 'export const Tip = () => null',
      'export const Input = () => null', 'export const ListRow = () => null', 'export const SegmentedControl = () => null',
      'export const ROUTES_AREA = "routes"', 'export const PANES_AREA = "panes"',
      'export const SIDEBAR_NAV_AREA = "sidebar.nav"',
      'export const STATUSBAR_AREAS = { left: "statusBar.left", right: "statusBar.right" }',
      'export const COMPOSER_AREAS = { actions: "composer.actions" }',
      'export const pluginSettingsHref = plugin => `/settings?plugin=${plugin}`',
      ''].join('\n'))
    const react = join(folder, 'react.mjs')
    writeFileSync(react, 'export const useEffect = () => {}\nexport const useRef = () => ({ current: null })\nexport const useState = v => [v, () => {}]\nexport const useCallback = f => f\nexport const useMemo = f => f()\n')
    const jsx = join(folder, 'jsx.mjs')
    writeFileSync(jsx, 'export const jsx = (type, props) => ({ type, props })\nexport const jsxs = jsx\n')
    const rewritten = readFileSync(PLUGIN, 'utf8')
      .replace("'@hermes/plugin-sdk'", `'${pathToFileURL(sdk).href}'`)
      .replace("'react/jsx-runtime'", `'${pathToFileURL(jsx).href}'`)
      .replace(/from 'react'/g, `from '${pathToFileURL(react).href}'`)
    const url = `data:text/javascript;base64,${Buffer.from(rewritten, 'utf8').toString('base64')}`
    const mod = await import(url)
    const plugin = mod.default
    assert.equal(plugin.id, 'avatar-map')
    assert.equal(typeof plugin.register, 'function')
    const pages = []
    const events = []
    const ctx = {
      register: c => { calls.push(c); return () => {} },
      registerMany: cs => { calls.push(...cs); return () => {} },
      registerSettingsPage: page => { pages.push(page); return () => {} },
      onEvent: type => { events.push(type); return () => {} },
      onDispose: () => {},
      setInterval: () => () => {},
      setTimeout: () => () => {},
      rest: async () => ({ ok: true, sceneSets: [], segments: [] }),
      storage: { get: (k, d) => d, set: () => {} }
    }
    plugin.register(ctx)
    const areas = calls.map(c => `${c.area}:${c.id}`).sort()
    assert.deepEqual(areas, ['composer.actions:call', 'panes:tile', 'routes:call', 'routes:moves', 'routes:packs', 'sidebar.nav:moves',
      'sidebar.nav:packs', 'statusBar.right:moves'], 'the Her moves page and the sidebar row that reaches it (AC 42)')
    assert.deepEqual(pages.map(page => [page.id, page.title, typeof page.render]), [['avatar-map', 'Avatar map', 'function']],
      'Settings ▸ Plugins ▸ Avatar map is the plugin’s own page (AC 37)')
    assert.deepEqual(events.sort(), ['message.complete', 'message.delta', 'message.start', 'plugin.avatar-map.cue',
      'voice.interrupted', 'voice.status', 'voice.transcript'],
      'the spoken stop word (voice.transcript stop_phrase) ends the call (AC 23); the turn events carry Thinking (AC 30)')
    assert.doesNotMatch(readFileSync(PLUGIN, 'utf8'), /avatar-mic'|toggleMic|MIC_ON|MIC_OFF/, 'no Mic button that only pretends (STORY S3a as built)')
  } finally {
    rmSync(folder, { recursive: true, force: true })
  }
})

test('a relative import cannot resolve from a base-less URL, which is why there is a bundle', async () => {
  const url = `data:text/javascript,${encodeURIComponent("import './lib/queue.mjs'; export default 1")}`
  await assert.rejects(import(url))
})

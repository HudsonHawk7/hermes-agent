// Hidden call-screen captures of the Look dropdown. Same idea as scene_builder pane shots.
// PNG only when HERMES_DESKTOP_E2E_HIDDEN=1. No show(), no window on the GM screen.
import assert from 'node:assert/strict'
import { existsSync, mkdirSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'
import { test } from 'node:test'
import { loadPlugin } from './load-bundle.mjs'
import { NO_CLIPS_YET, PICK_A_LOOK } from '../src/look.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const Q = String.fromCharCode(39)
const NL = String.fromCharCode(10)
const SCREENS = ['look-open', 'look-disabled', 'look-pick']

const ANIME_UNREADY = [
  { id: 'anime', name: 'Anime', ready: false, reason: NO_CLIPS_YET },
  { id: 'call', name: 'Realistic', ready: true, reason: null },
]
const BOTH_READY = [
  { id: 'anime', name: 'Anime', ready: true, reason: null },
  { id: 'call', name: 'Realistic', ready: true, reason: null },
]

function looksAnswer(picked, looks) {
  return async path => {
    if (path === '/looks' || path.startsWith('/looks?')) {
      return { ok: true, picked, looks }
    }
  }
}

function callRoute(loaded) {
  return loaded.contributions.find(c => c.id === 'call' && c.area === 'routes')
}

function expand(node) {
  if (node == null || node === false || node === true) return node
  if (typeof node === 'string' || typeof node === 'number') return node
  if (Array.isArray(node)) return node.map(expand)
  if (typeof node !== 'object') return node
  if (typeof node.type === 'function') {
    const kids = node.props && node.props.children
    const empty = kids == null || kids === false || (Array.isArray(kids) && kids.length === 0)
    if (empty) return expand(node.type(node.props || {}))
  }
  const props = node.props || {}
  const kids = Array.isArray(props.children) ? props.children.map(expand) : expand(props.children)
  return { type: node.type, props: { ...props, children: kids }, key: node.key }
}

function walk(node, visit) {
  if (node == null || typeof node !== 'object') return
  if (Array.isArray(node)) {
    node.forEach(item => walk(item, visit))
    return
  }
  visit(node)
  walk(node.props && node.props.children, visit)
}

function findTestId(node, id) {
  let found = null
  walk(node, item => {
    if (item && item.props && item.props['data-testid'] === id) found = item
  })
  return found
}

function textOf(node) {
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  const bits = []
  walk(node, item => {
    const kids = item.props && item.props.children
    if (typeof kids === 'string' || typeof kids === 'number') bits.push(String(kids))
  })
  return bits.join(' ')
}

function renderCall(loaded) {
  if (typeof loaded.beginRender === 'function') loaded.beginRender()
  return expand(callRoute(loaded).render())
}

function clickLook(tree) {
  const button = findTestId(tree, 'avatar-look-button')
  assert.ok(button, 'Look button is on the call header')
  assert.equal(typeof button.props.onClick, 'function', 'Look button is the real control')
  button.props.onClick()
}

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
}

function styleOf(value) {
  if (value == null) return ''
  if (typeof value === 'string') return value
  return Object.entries(value)
    .filter(pair => pair[1] != null && pair[1] !== false)
    .map(pair => pair[0].replace(/[A-Z]/g, m => '-' + m.toLowerCase()) + ':' + pair[1])
    .join(';')
}

function toHtml(node) {
  if (node == null || node === false || node === true) return ''
  if (typeof node === 'string' || typeof node === 'number') return escapeHtml(node)
  if (Array.isArray(node)) return node.map(toHtml).join('')
  const props = node.props || {}
  const tag = typeof node.type === 'string' ? node.type : 'div'
  const attrs = Object.entries(props)
    .filter(pair => pair[0] !== 'children' && !pair[0].startsWith('on') && pair[1] != null && pair[1] !== false)
    .map(pair => {
      const name = pair[0] === 'className' ? 'class' : pair[0]
      if (pair[0] === 'style') return ' style=' + Q + escapeHtml(styleOf(pair[1])) + Q
      if (pair[1] === true) return ' ' + name
      return ' ' + name + '=' + Q + escapeHtml(pair[1]) + Q
    })
    .join('')
  return '<' + tag + attrs + '>' + toHtml(props.children) + '</' + tag + '>'
}

function page(title, body) {
  return '<!doctype html><html><head><meta charset=utf-8><title>' + escapeHtml(title) + '</title>'
    + '<style>'
    + 'html,body{margin:0;padding:0;background:#0e0c0a;color:#e8e4dc;font:13px/1.4 Segoe UI,system-ui,sans-serif;width:800px;height:640px}'
    + '#call{width:800px;height:600px;position:relative;overflow:visible}'
    + '.cap{margin:0;padding:8px 12px;font:12px Consolas,monospace;color:#c4b8a8}'
    + 'button{border:1px solid #5a5048;background:#1a1612;color:#e8e4dc;border-radius:999px;padding:4px 10px;font-size:12px}'
    + '.relative{position:relative;display:inline-block}'
    + '.absolute{position:absolute}'
    + '.z-30{z-index:30}'
    + '.mt-1{margin-top:4px}'
    + '.min-w-56{min-width:14rem}'
    + '.text-red-600{color:#dc2626 !important}'
    + '.border-red-500{border-color:#ef4444 !important}'
    + '.opacity-50{opacity:.5}'
    + '[data-testid=avatar-stage]{min-height:240px;background:#000}'
    + '[data-testid=avatar-her]{min-width:120px;min-height:200px;background:#111;border:1px dashed #333}'
    + '[aria-disabled=true]{opacity:.5}'
    + '[data-testid=avatar-look-menu]{background:#161310;border:1px solid #3a3228;padding:4px 0}'
    + '[data-testid=avatar-look-menu] button{display:block;width:100%;text-align:left;border-radius:0;border:0}'
    + '</style></head><body><p class=cap>' + escapeHtml(title) + '</p><div id=call>' + body + '</div></body></html>'
}

async function openCall(onRest) {
  const loaded = await loadPlugin(onRest ? { onRest } : {})
  await loaded.actions.open()
  return loaded
}

test('hidden capture writes Look dropdown open, a disabled skin with its reason, and red Pick a look', async () => {
  const out = process.env.HERMES_HIDDEN_CAPTURE_DIR || join(tmpdir(), 'avatar-map-look-captures')
  mkdirSync(out, { recursive: true })
  const written = []
  const wantPng = process.env.HERMES_DESKTOP_E2E_HIDDEN === '1'
  const capture = (id, tree) => {
    const htmlPath = join(out, id + '.html')
    writeFileSync(htmlPath, page('Avatar map — ' + id, toHtml(tree)))
    written.push(htmlPath)
  }

  const opened = await openCall(looksAnswer('call', BOTH_READY))
  let tree = renderCall(opened)
  clickLook(tree)
  tree = renderCall(opened)
  const openMenu = findTestId(tree, 'avatar-look-menu')
  assert.ok(openMenu, 'dropdown open: Look menu is in the tree after clicking the real button')
  assert.equal(findTestId(tree, 'avatar-look-button').props['aria-expanded'], true)
  assert.ok(findTestId(tree, 'avatar-look-option-anime'))
  assert.ok(findTestId(tree, 'avatar-look-option-call'))
  capture('look-open', tree)

  const blocked = await openCall(looksAnswer('call', ANIME_UNREADY))
  tree = renderCall(blocked)
  clickLook(tree)
  tree = renderCall(blocked)
  const anime = findTestId(tree, 'avatar-look-option-anime')
  assert.ok(findTestId(tree, 'avatar-look-menu'), 'disabled capture still has the menu open')
  assert.ok(anime, 'Anime is listed')
  assert.equal(anime.props.disabled, true)
  assert.equal(anime.props['aria-disabled'], true)
  assert.equal(anime.props.title, NO_CLIPS_YET)
  assert.match(textOf(anime), /Anime — no clips yet: make a still pack in this look/)
  capture('look-disabled', tree)

  const pick = await openCall(looksAnswer(null, ANIME_UNREADY))
  tree = renderCall(pick)
  const button = findTestId(tree, 'avatar-look-button')
  assert.ok(button, 'Pick a look button is on the call')
  assert.equal(textOf(button), PICK_A_LOOK)
  assert.match(String(button.props.className), /text-red-600/)
  assert.match(String(button.props.className), /border-red-500/)
  assert.equal(findTestId(tree, 'avatar-look-menu'), null, 'Pick a look capture is the closed dropdown')
  assert.equal(findTestId(tree, 'avatar-fill'), null, 'stage has no fill clip')
  const her = findTestId(tree, 'avatar-her')
  assert.ok(her, 'empty stage still has her box')
  assert.equal(her.props['data-playing'] || '', '')
  assert.match(textOf(tree), /Pick a look/)
  capture('look-pick', tree)

  if (wantPng) {
    const shot = spawnSync(process.execPath, [join(HERE, 'chrome-shot.mjs'), out].concat(SCREENS), {
      encoding: 'utf8',
      timeout: 180000,
      windowsHide: true,
    })
    assert.equal(shot.status, 0, shot.stdout + shot.stderr)
    for (const id of SCREENS) {
      const pngPath = join(out, id + '.png')
      assert.ok(existsSync(pngPath), 'missing ' + pngPath)
      written.push(pngPath)
    }
  }
  assert.equal(written.filter(p => p.endsWith('.html')).length, SCREENS.length)
  writeFileSync(join(out, 'README.txt'), [
    'Avatar map Look dropdown hidden captures (Probe R2 of t_dbc2f871).',
    'screens: ' + SCREENS.join(', '),
    'html: ' + written.filter(p => p.endsWith('.html')).length,
    'png: ' + written.filter(p => p.endsWith('.png')).length,
    'look-open: both skins ready, real Look button clicked, menu open.',
    'look-disabled: Anime listed, disabled, reason is the no-clips line.',
    'look-pick: no stored look, button reads Pick a look in red, stage has no fill and no playing clip.',
    'PNG: set HERMES_DESKTOP_E2E_HIDDEN=1 and HERMES_HIDDEN_CAPTURE_DIR. No show(), no live profile.',
    '',
  ].join(NL))
})

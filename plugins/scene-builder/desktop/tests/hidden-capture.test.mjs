import assert from 'node:assert/strict'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { spawnSync } from 'node:child_process'
import { DEFAULT_RESULTS, findAll, findScreen, findTestId, loadPlugin, textOf } from './load-bundle.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))

const SCREENS = ['quick', 'finetune', 'recipes', 'parts', 'notsetup', 'send', 'results']
const SENT_CARD = [
  'Scene card for probe.',
  'kind: video',
  'length: 10.12 s',
  'who: Judson and the probe',
  'place: the porch at dusk',
  'outfit: the red dress',
  'action: she turns and laughs',
  'camera: waist-up, slow push in',
  'light: let her pick',
  'heat: spicy',
  'frame: portrait',
  'engine.model: minimax-h3-i2v',
  'loras: h3-mystic-xxx-v5 0.5, h3-better-motion 0.6, h3-vbvr-video-reasoning 0.8',
  'parts: 2',
  'spark: 162 per part, 324 total Spark',
].join('\n')

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[ch]))
}

function toHtml(node) {
  if (node == null || node === false || node === true) {
    return ''
  }
  if (typeof node === 'string' || typeof node === 'number') {
    return escapeHtml(node)
  }
  if (Array.isArray(node)) {
    return node.map(toHtml).join('')
  }
  const props = node.props || {}
  const tag = typeof node.type === 'string' ? node.type : 'div'
  if (tag === 'style') {
    return `<style>${typeof props.children === 'string' ? props.children : ''}</style>`
  }
  if (tag === 'Button') {
    return `<button type="button"${props.disabled ? ' disabled' : ''}>${escapeHtml(props.label || '')}</button>`
  }
  if (tag === 'Badge') {
    return `<span class="sb-badge">${escapeHtml(props.label || '')}</span>`
  }
  const attrs = Object.entries(props)
    .filter(([key, value]) => key !== 'children' && !key.startsWith('on') && value != null && value !== false)
    .map(([key, value]) => {
      const name = key === 'className' ? 'class' : key
      if (value === true) {
        return ` ${name}`
      }
      return ` ${name}="${escapeHtml(value)}"`
    })
    .join('')
  return `<${tag}${attrs}>${toHtml(props.children)}</${tag}>`
}

function page(title, body, composer = '', shotHeight = 720) {
  const box = composer
    ? `<textarea id="composer" readonly>${escapeHtml(composer)}</textarea>`
    : '<textarea id="composer" readonly placeholder="Message probe…"></textarea>'
  const paneHeight = shotHeight - 160
  return `<!doctype html><html><head><meta charset="utf-8"><title>${escapeHtml(title)}</title>
<meta name="viewport" content="width=360">
<meta name="sb-shot-height" content="${shotHeight}">
<style>
html,body{margin:0;padding:0;background:#0e0c0a;width:360px;height:${shotHeight}px;overflow:hidden}
#sb-pane{width:360px;height:${paneHeight}px;overflow:hidden;position:relative}
.sb{height:auto !important;overflow:visible !important}
#composer-wrap{width:344px;height:144px;margin:8px;border-top:1px solid #2a241c;padding-top:8px}
#composer{width:100%;height:132px;box-sizing:border-box;resize:none;border:1px solid #3a3228;border-radius:8px;background:#161310;color:#e8e4dc;font:12px/1.4 Consolas,monospace;padding:6px}
</style></head>
<body><div id="sb-pane">${body}</div><div id="composer-wrap" data-testid="composer-mock">${box}</div></body></html>`
}

test('hidden capture writes one HTML (and PNG when a hidden chrome exists) per screen', async () => {
  // Results come from a real GET /results dump when HERMES_HIDDEN_RESULTS_JSON names one (slice 6 proof on the
  // probe's renders folder); the composer box under the pane shows exactly what host.composer.submit received.
  const resultsJson = process.env.HERMES_HIDDEN_RESULTS_JSON
  const results = resultsJson ? JSON.parse(readFileSync(resultsJson, 'utf8')).results : DEFAULT_RESULTS
  const grid = [5.17, 5.88, 6.58, 7.29, 8.0, 8.71, 9.42, 10.12, 10.83, 11.54, 12.25, 12.96, 13.67, 14.38, 15.08]
    .map((seconds, n) => ({ frames: 124 + n * 17, seconds }))
  // Rules keep this one-version detail. History rewrites the same object after that shot.
  const styleDetail = {
    id: 'his-style',
    active: true,
    current: {
      version: 1,
      name: 'His Style',
      always: [{ text: 'keep the jacket', source: 'action' }],
      avoid: ['hat'],
      refuseWords: ['bare'],
    },
    versions: [
      { version: 1, name: 'His Style', savedBy: 'gm', always: [{ text: 'keep the jacket' }], avoid: ['hat'], refuseWords: ['bare'] },
    ],
    drafts: [],
  }
  const plugin = await loadPlugin({
    results,
    styleDetail,
    sendBody: { ok: true, message: SENT_CARD },
    quoteBody: {
      spark: { perPart: 162, total: 162, unit: 'Spark', source: 'measured', measuredAt: 10 },
      clip: { durations: grid, fps: 24, secondsMin: 5.17, secondsMax: 15.08, delivered: null },
    },
    optionsBody: {
      groups: {
        place: ['hotel balcony, night, city lights', 'her bedroom, morning', 'kitchen, soft daylight'],
        outfit: ['black dress', 'as is', 'oversized shirt'],
        action: ['slow dance, close', 'laughing together'],
        camera: ['waist-up, slow push in', 'close-up, still'],
        light: ['warm, low', 'golden hour', 'candlelight'],
      },
    },
    castBody: { cast: [{ id: 'solara', name: 'Solara', face: null }, { id: 'judson', name: 'Judson', face: null }], reason: null },
  })
  plugin.actions.setField('who', 'Judson and the probe')
  plugin.actions.setField('place', 'the porch at dusk')
  plugin.actions.setField('outfit', 'the red dress')
  plugin.actions.setField('action', 'she turns and laughs')
  plugin.actions.pick('camera', 'waist-up, slow push in')
  plugin.actions.letHerPick('light')
  plugin.actions.setHeat(2)
  plugin.actions.setFrame('portrait')
  plugin.actions.setParts(2)
  await plugin.actions.quote()
  const out = process.env.HERMES_HIDDEN_CAPTURE_DIR || join(tmpdir(), 'scene-builder-captures')
  mkdirSync(out, { recursive: true })
  const written = []
  const wantPng = process.env.HERMES_DESKTOP_E2E_HIDDEN === '1'
  const composerText = () => (plugin.composerCalls.length ? plugin.composerCalls[plugin.composerCalls.length - 1].text : '')
  const capture = (id, screen, tree, shotHeight = 720) => {
    assert.ok(findScreen(tree, screen), `screen ${screen} missing from capture render`)
    const htmlPath = join(out, `${id}.html`)
    writeFileSync(htmlPath, page(`Scene builder — ${id}`, toHtml(tree), composerText(), shotHeight))
    written.push(htmlPath)
  }
  const click = node => {
    const fn = node && node.props && node.props.onClick
    assert.equal(typeof fn, 'function', 'missing click')
    return fn({ target: { value: node.props.value } })
  }
  const type = (node, value) => {
    const fn = node && node.props && node.props.onInput
    assert.equal(typeof fn, 'function', 'missing input')
    return fn({ target: { value } })
  }
  for (const id of SCREENS) {
    plugin.actions.setScreen(id)
    if (id === 'send') {
      await plugin.actions.quote()
    }
    if (id === 'results') {
      const first = results.find(row => row && row.recipeMissing === false) || results[0]
      plugin.actions.openResult(first ? first.id : 'clip-new')
    }
    capture(id, id, plugin.render())
  }
  // send-before: the card is quoted and ready, her composer is empty. send-after: Generate ran, the card is
  // in the composer (host.composer.submit) and the pane says sent to probe.
  plugin.actions.setScreen('send')
  await plugin.actions.quote()
  assert.equal(composerText(), '')
  capture('send-before', 'send', plugin.render())
  await plugin.actions.generate()
  assert.equal(composerText(), SENT_CARD)
  const after = plugin.render()
  assert.match(textOf(findTestId(findScreen(after, 'send'), 'sb-send-status')), /^sent to probe$/)
  capture('send-after', 'send', after)
  await plugin.actions.openRules('his-style')
  const rules = plugin.render()
  assert.match(textOf(findTestId(rules, 'sb-rules-title')), /His Style v1/)
  assert.match(textOf(rules), /keep the jacket/)
  assert.match(textOf(rules), /Save as v2/)
  capture('styles-rules', 'rules', rules)
  // Same shape as the go-back node test. Older row gets Go back. Current row does not.
  styleDetail.current = { version: 2, name: 'His Style', always: [], avoid: [], refuseWords: [] }
  styleDetail.versions = [
    { version: 1, name: 'His Style', savedBy: 'gm', always: [], avoid: [], refuseWords: [] },
    { version: 2, name: 'His Style', savedBy: 'gm', always: [], avoid: [], refuseWords: [] },
  ]
  await plugin.actions.openHistory('his-style')
  const history = plugin.render()
  // One version draws no Go back. Probe hold on 0d882c38: older row has the button, current does not.
  assert.match(textOf(history), /Go back writes a new version/)
  const backs = findAll(history, item => item.props && item.props['data-testid'] === 'sb-go-back')
  assert.equal(backs.length, 1)
  assert.equal(backs[0].props['data-version'], '1')
  assert.equal(findTestId(history, 'sb-history-current') != null, true)
  capture('styles-history', 'history', history)
  const tall = 1400
  plugin.actions.setScreen('quick')
  click(findTestId(plugin.render(), 'sb-new-style'))
  type(findTestId(plugin.render(), 'sb-draft-name'), 'Anime')
  type(findTestId(plugin.render(), 'sb-draft-notes'), 'make an anime version')
  assert.match(textOf(findTestId(plugin.render(), 'sb-draft-notes')), /make an anime version/)
  const beforeMake = plugin.calls.length
  await click(findTestId(plugin.render(), 'sb-draft-make'))
  const drafted = plugin.render()
  const made = plugin.calls.slice(beforeMake)
  assert.match(textOf(findTestId(drafted, 'sb-draft-diff')), /anime/)
  assert.match(textOf(findTestId(drafted, 'sb-draft-status')), /is a draft, not a version/)
  assert.match(textOf(findTestId(drafted, 'sb-draft-unsaved')), /Nothing saved/)
  assert.match(textOf(findTestId(drafted, 'sb-draft-not-on')), /Not on\./)
  assert.equal(findTestId(drafted, 'sb-quote-clip'), null)
  assert.ok(findTestId(drafted, 'sb-quote-still'))
  assert.equal(findTestId(drafted, 'sb-draft-saved'), null)
  assert.equal(made.some(call => /\/versions$/.test(call.path)), false)
  assert.equal(made.some(call => call.path.endsWith('/save')), false)
  assert.equal(made.some(call => call.path.endsWith('/active-style')), false)
  assert.match(textOf(findTestId(drafted, 'sb-draft-notes')), /make an anime version/)
  capture('styles-draft-diff', 'draft', drafted, tall)
  const takesBefore = plugin.calls.filter(call => call.path.endsWith('/takes')).length
  await plugin.actions.quoteTake('clip', false)
  const early = plugin.render()
  assert.match(textOf(findTestId(early, 'sb-draft-error')), /Quote the still first/)
  assert.equal(plugin.calls.filter(call => call.path.endsWith('/takes')).length, takesBefore)
  assert.equal(findTestId(early, 'sb-quote-clip'), null)
  capture('styles-clip-early', 'draft', early, tall)
  await click(findTestId(plugin.render(), 'sb-quote-still'))
  const stilled = plugin.render()
  assert.match(textOf(findTestId(stilled, 'sb-draft-spark')), /12 premiumSpark/)
  assert.ok(findTestId(stilled, 'sb-quote-clip'))
  assert.equal(findTestId(stilled, 'sb-draft-error'), null)
  capture('styles-still-quoted', 'draft', stilled, tall)
  await click(findTestId(stilled, 'sb-quote-clip'))
  await click(findTestId(plugin.render(), 'sb-again'))
  const again = plugin.render()
  assert.match(textOf(findTestId(again, 'sb-style-unchanged')), /style file was not edited/)
  assert.deepEqual(
    findAll(again, item => item.props && item.props['data-take']).map(row => row.props['data-take']),
    ['2', '3'],
  )
  assert.ok(plugin.calls.some(call => call.path.endsWith('/takes') && call.body && call.body.again === true))
  capture('styles-again', 'draft', again, tall)
  await click(findTestId(plugin.render(), 'sb-thumb-down'))
  await click(findAll(plugin.render(), item => item.props && item.props['data-avoid'] === 'plastic')[0])
  const feedback = plugin.render()
  assert.match(textOf(findTestId(feedback, 'sb-draft-feedback')), /plastic/)
  assert.equal(findTestId(feedback, 'sb-draft-saved'), null)
  capture('styles-feedback', 'draft', feedback, tall)
  await click(findTestId(plugin.render(), 'sb-draft-save'))
  const saved = plugin.render()
  assert.match(textOf(findTestId(saved, 'sb-draft-saved')), /Not on until you tap the tile/)
  assert.match(textOf(findTestId(saved, 'sb-draft-not-on')), /Not on\./)
  assert.equal(findTestId(saved, 'sb-draft-unsaved'), null)
  assert.equal(findTestId(saved, 'sb-draft-status'), null)
  assert.equal(findTestId(saved, 'sb-draft-save'), null)
  assert.equal(/is a draft, not a version/.test(textOf(saved)), false)
  assert.equal(plugin.calls.some(call => call.path.endsWith('/active-style')), false)
  assert.equal(plugin.calls.some(call => /\/versions$/.test(call.path)), false)
  assert.ok(plugin.calls.some(call => call.path.endsWith('/save')))
  capture('styles-draft-save', 'draft', saved, tall)
  plugin.actions.setScreen('results')
  await click(findTestId(plugin.render(), 'sb-refine-clip-new'))
  const refine = plugin.render()
  assert.ok(findScreen(refine, 'refine'))
  assert.match(textOf(findTestId(refine, 'sb-refine-edit')), /Edit this picture/)
  assert.match(textOf(findTestId(refine, 'sb-refine-clip')), /Make it a clip/)
  assert.ok(findTestId(refine, 'sb-group-mood'))
  capture('styles-refine', 'refine', refine, tall)
  const ALL = [...SCREENS, 'send-before', 'send-after', 'styles-rules', 'styles-history', 'styles-draft-diff', 'styles-clip-early', 'styles-still-quoted', 'styles-again', 'styles-feedback', 'styles-draft-save', 'styles-refine']
  if (wantPng) {
    const shot = spawnSync(process.execPath, [join(HERE, 'chrome-shot.mjs'), out, ...ALL], {
      encoding: 'utf8',
      timeout: 180000,
      windowsHide: true,
    })
    assert.equal(shot.status, 0, shot.stdout + shot.stderr)
    for (const id of ALL) {
      const pngPath = join(out, `${id}.png`)
      assert.ok(existsSync(pngPath), `missing ${pngPath}`)
      written.push(pngPath)
    }
  }
  assert.equal(written.filter(p => p.endsWith('.html')).length, ALL.length)
  writeFileSync(join(out, 'README.txt'), [
    'Scene builder v2 pane — styles tab hidden captures (artboards 1, 2, 5) plus the new-style loop (artboards 3, 4, 5 top).',
    `screens: ${ALL.join(', ')}`,
    `html: ${written.filter(p => p.endsWith('.html')).length}`,
    `png: ${written.filter(p => p.endsWith('.png')).length}`,
    `results source: ${resultsJson ? resultsJson : 'harness fixtures (DEFAULT_RESULTS)'}`,
    'send-before: card quoted, composer empty. send-after: card typed into the composer through host.composer.submit; pane says sent to probe.',
    'styles-history: v1 has Go back, v2 is current. A go-back writes a new version. The old file is not edited.',
    'styles-draft-diff: after Make the draft. Diff is on screen. Notes are in the box, not only a value attribute. Quote the still is there. Quote a test clip is not. Nothing saved. Not on. No /versions, /save, or /active-style.',
    'styles-clip-early: quoting a clip before the still returns shows Quote the still first and writes no clip take.',
    'styles-still-quoted: price line is on screen and the clip control has appeared.',
    'styles-again: Again wrote take 3. The earlier clip stays take 2. The screen says the style file was not edited.',
    'styles-feedback: thumb down plus the plastic chip, visible in the feedback line, not only an API row.',
    'styles-draft-save: Save is a separate tap. The draft line and the Save button are gone. Saved as v1. Not on until you tap the tile. Style is not on.',
    'The composer box under the pane is the harness mock of her chat composer, fed by the exact host.composer.submit text.',
    'PNG: set HERMES_DESKTOP_E2E_HIDDEN=1 and HERMES_HIDDEN_CAPTURE_DIR against the probe profile.',
    '',
  ].join('\n'))
})

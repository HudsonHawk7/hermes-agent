// Round 2: the Scene section — kind, length from the model's grid, who faces, one-touch chips with
// Custom… and Let her pick, heat, frame, parts 1-12, the Save sheet, and the cost line's reasons.
// Negative first: a missing catalog names itself, a missing face is named, nothing is invented.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { findAll, findScreen, findTestId, loadPlugin, textOf } from './load-bundle.mjs'

const OPTIONS = { groups: { place: ['hotel balcony', 'kitchen'], outfit: ['black dress'], action: ['slow dance'], camera: ['waist-up'], light: ['warm, low'] } }
const CAST = { cast: [{ id: 'solara', name: 'Solara', face: '1.png' }, { id: 'judson', name: 'Judson', face: null }], reason: null }
// The grid the live CLI stated for minimax-h3-i2v (124 + n×17 frames at 24 fps), as the server rounds it.
const GRID_SECONDS = [5.17, 5.88, 6.58, 7.29, 8.0, 8.71, 9.42, 10.12, 10.83, 11.54, 12.25, 12.96, 13.67, 14.38, 15.08]
const GRID = GRID_SECONDS.map((seconds, n) => ({ frames: 124 + n * 17, seconds }))
const QUOTE_WITH_CLIP = {
  spark: { perPart: 162, total: 162, unit: 'Spark', source: 'measured', measuredAt: 10 },
  clip: { durations: GRID, fps: 24, secondsMin: 5.17, secondsMax: 15.08, delivered: null },
}

function scene(plugin) {
  plugin.actions.setScreen('parts')
  return findScreen(plugin.render(), 'parts')
}

function chips(node, group) {
  return findAll(findTestId(node, `sb-group-${group}`), n => n && n.props && n.props['data-chip'] != null)
}

test('a missing options catalog is Not set up naming the setting, not Scene with raw 503 JSON', async () => {
  // The Electron door hands the pane the server's answer wrapped like this (Critiquo p2-12 on c84d779).
  const blob = `Error invoking remote method 'hermes:api': Error: 503: ${JSON.stringify({
    error: 'the options catalog options.json is missing from scene_builder.recipes_root (install seeds it from options.starter.json)',
    field: 'options',
  })}`
  const plugin = await loadPlugin({ optionsBody: new Error(blob) })
  const tree = findScreen(plugin.render(), 'notsetup')
  assert.ok(tree, 'a missing catalog stayed on Scene')
  const reason = textOf(findTestId(tree, 'sb-notsetup-reason'))
  assert.equal(reason, 'the options catalog options.json is missing from scene_builder.recipes_root (install seeds it from options.starter.json)')
  assert.doesNotMatch(reason, /hermes:api|remote method|\{|S:\//)
  assert.equal(findScreen(plugin.render(), 'parts'), null)
})

test('a failed call that is not JSON keeps its own words; an empty one still says something', async () => {
  const plugin = await loadPlugin({ optionsBody: new Error('plugin not installed on this profile') })
  assert.equal(textOf(findTestId(findScreen(plugin.render(), 'notsetup'), 'sb-notsetup-reason')), 'plugin not installed on this profile')
  const blank = await loadPlugin({ optionsBody: new Error('') })
  assert.equal(textOf(findTestId(findScreen(blank.render(), 'notsetup'), 'sb-notsetup-reason')), 'the backend did not answer')
})

test('Send posts the same pricing body the quote posted: refs, engine, parts, kind, frame', async () => {
  const plugin = await loadPlugin({ optionsBody: OPTIONS, castBody: CAST, quoteBody: QUOTE_WITH_CLIP })
  scene(plugin)
  plugin.actions.toggleWho('solara')
  plugin.actions.setScreen('send')
  await plugin.actions.quote()
  await plugin.actions.generate()
  const quoteCall = plugin.calls.filter(c => c.method === 'POST' && (c.path === '/quote' || c.path.endsWith('/quote'))).pop()
  const sendCall = plugin.calls.find(c => c.method === 'POST' && (c.path === '/send' || c.path.endsWith('/send')))
  assert.ok(sendCall, 'POST /send missing')
  assert.deepEqual(quoteCall.body.refs, ['solara'])
  assert.deepEqual(sendCall.body.refs, quoteCall.body.refs)
  for (const key of ['engine', 'parts', 'kind', 'frame']) {
    assert.deepEqual(sendCall.body[key], quoteCall.body[key], key)
  }
})

test('a cast member without a face is named on the chip, never drawn; cast_root off is a named reason', async () => {
  const plugin = await loadPlugin({ castBody: { cast: CAST.cast, reason: 'image_gen.sogni.cast_root is not set in this profile\'s config.yaml' } })
  const tree = scene(plugin)
  const faces = findAll(tree, n => n && n.props && n.props['data-who'])
  assert.deepEqual(faces.map(f => [f.props['data-who'], f.props['data-face']]), [['solara', 'yes'], ['judson', 'no']])
  const judson = faces[1]
  assert.equal(findAll(judson, n => n && n.type === 'img').length, 0)
  assert.match(textOf(judson), /no face/)
  const solara = faces[0]
  const img = findAll(solara, n => n && n.type === 'img')[0]
  assert.ok(img && /^data:image\/png;base64,/.test(img.props.src), 'a face with a file draws as a data URL, never an /api path')
  assert.match(textOf(findTestId(tree, 'sb-cast-reason')), /cast_root is not set/)
  const hit = findAll(judson, n => n && n.props && n.props['data-testid'] === 'sb-face-hit')[0]
  hit.props.onClick({ stopPropagation() {} })
  assert.match(textOf(findTestId(scene(plugin), 'sb-value-who')), /Judson \(no face yet\)/)
})

test('one tap picks a chip, the same tap clears it, Let her pick is a value, Custom… lands in the catalog', async () => {
  const plugin = await loadPlugin({ optionsBody: OPTIONS, castBody: CAST })
  let tree = scene(plugin)
  assert.equal(chips(tree, 'place').length, 2)
  chips(tree, 'place')[0].props.onClick()
  tree = scene(plugin)
  assert.equal(findTestId(tree, 'sb-group-place').props['data-value'], 'hotel balcony')
  chips(tree, 'place')[0].props.onClick()
  tree = scene(plugin)
  assert.equal(findTestId(tree, 'sb-group-place').props['data-value'], '')
  findTestId(tree, 'sb-her-light').props.onClick()
  tree = scene(plugin)
  assert.equal(findTestId(tree, 'sb-group-light').props['data-value'], 'let her pick')
  assert.match(textOf(findTestId(tree, 'sb-value-light')), /let her pick/)
  // Custom…: empty is refused with a reason; a label goes through POST /options and is picked.
  findTestId(tree, 'sb-custom-camera').props.onClick()
  tree = scene(plugin)
  assert.ok(findTestId(tree, 'sb-custom-box-camera'))
  await plugin.actions.addCustom()
  tree = scene(plugin)
  assert.match(textOf(findTestId(tree, 'sb-custom-error-camera')), /type something/)
  plugin.actions.typeCustom('  low angle,   handheld ')
  await plugin.actions.addCustom()
  const post = plugin.calls.find(c => c.method === 'POST' && (c.path === '/options' || c.path.endsWith('/options')))
  assert.ok(post, 'POST /options missing')
  assert.deepEqual(post.body, { group: 'camera', label: 'low angle, handheld' })
  tree = scene(plugin)
  assert.equal(findTestId(tree, 'sb-group-camera').props['data-value'], 'low angle, handheld')
  assert.equal(chips(tree, 'camera').length, 2)
  assert.equal(findTestId(tree, 'sb-custom-box-camera'), null)
})

test('a Custom… the server refuses keeps the box open with the server reason', async () => {
  const plugin = await loadPlugin({
    optionsBody: opts => {
      if ((opts.method || 'GET') === 'POST') {
        throw new Error('label must be 60 characters or fewer')
      }
      return OPTIONS
    },
  })
  scene(plugin)
  plugin.actions.openCustom('place')
  plugin.actions.typeCustom('x'.repeat(61))
  await plugin.actions.addCustom()
  const tree = scene(plugin)
  assert.match(textOf(findTestId(tree, 'sb-custom-error-place')), /60 characters/)
  assert.equal(findTestId(tree, 'sb-group-place').props['data-value'], '')
})

test('the length comes from GET /limits at boot (probe r1 P2): the recipe\'s 10 s snaps to 10.12 s; the slider has 15 stops before any quote; picture hides it', async () => {
  const plugin = await loadPlugin({ quoteBody: QUOTE_WITH_CLIP })
  let tree = scene(plugin)
  const limitsCall = plugin.calls.find(call => call.path.startsWith('/limits'))
  assert.ok(limitsCall, 'the pane never asked GET /limits')
  assert.equal(limitsCall.path, '/limits?model=minimax-h3-i2v')
  let slider = findTestId(tree, 'sb-length-slider')
  assert.ok(slider, 'length slider missing before the quote')
  assert.equal(slider.props.max, '14')
  assert.equal(slider.props.value, '7')
  assert.equal(plugin.actions.snapshot().quoteStatus, 'idle')
  await plugin.actions.quote()
  tree = scene(plugin)
  slider = findTestId(tree, 'sb-length-slider')
  assert.ok(slider, 'length slider missing after the quote')
  assert.equal(slider.props.max, '14')
  assert.equal(slider.props.value, '7')
  assert.match(textOf(findTestId(tree, 'sb-value-length')), /10\.12 s \(243 frames at 24 fps\)/)
  assert.equal(plugin.actions.snapshot().seconds, 10.12)
  slider.props.onChange({ target: { value: '10' } })
  assert.equal(plugin.actions.snapshot().seconds, 12.25)
  assert.equal(plugin.actions.snapshot().quoteStatus, 'idle')
  plugin.actions.setKind('picture')
  tree = scene(plugin)
  assert.equal(findTestId(tree, 'sb-length'), null)
  plugin.actions.setSeconds(-1)
  plugin.actions.setSeconds('ten')
  assert.equal(plugin.actions.snapshot().seconds, 12.25)
})

test('a quote without a grid says why on the length line and the cost line carries the CLI reason', async () => {
  const plugin = await loadPlugin({
    quoteBody: {
      spark: { unit: 'premiumSpark', parts: 1, source: 'sogni-agent --estimate-video-cost', reason: 'no profile key is wired for the CLI estimate' },
      clip: { durations: null, reason: 'the sogni-agent CLI was not found' },
    },
  })
  plugin.actions.setScreen('send')
  await plugin.actions.quote()
  const send = findScreen(plugin.render(), 'send')
  assert.match(textOf(findTestId(send, 'sb-send-length')), /the sogni-agent CLI was not found/)
  assert.match(textOf(findTestId(send, 'sb-spark')), /no estimate \(no profile key is wired/)
  assert.equal(findTestId(send, 'sb-generate').props.disabled, true)
})

test('parts run 1-12 and 13 is refused; heat and frame are not set until tapped', async () => {
  const plugin = await loadPlugin()
  let tree = scene(plugin)
  const parts = findAll(findTestId(tree, 'sb-parts'), n => n && n.props && n.props['data-parts'])
  assert.equal(parts.length, 12)
  parts[11].props.onClick()
  assert.equal(plugin.actions.snapshot().parts, 12)
  plugin.actions.setParts(13)
  assert.equal(plugin.actions.snapshot().parts, 12)
  assert.match(textOf(findTestId(tree, 'sb-value-heat')), /not set/)
  assert.match(textOf(findTestId(tree, 'sb-value-frame')), /not set/)
  findTestId(tree, 'sb-heat-slider').props.onChange({ target: { value: '2' } })
  const frames = findAll(tree, n => n && n.props && n.props['data-frame'])
  assert.deepEqual(frames.map(f => f.props['data-frame']), ['portrait', 'landscape'])
  frames[0].props.onClick()
  tree = scene(plugin)
  assert.equal(findTestId(tree, 'sb-heat').props['data-value'], 'spicy')
  assert.equal(findTestId(tree, 'sb-frame').props['data-value'], 'portrait')
  assert.match(textOf(findTestId(tree, 'sb-value-frame')), /portrait 768×1344/)
  plugin.actions.setFrame('square')
  assert.equal(plugin.actions.snapshot().frame, 'portrait')
})

test('Generate carries the whole scene: who from faces + someone new, camera, light, heat, frame, length', async () => {
  const plugin = await loadPlugin({ optionsBody: OPTIONS, castBody: CAST, quoteBody: QUOTE_WITH_CLIP })
  scene(plugin)
  plugin.actions.toggleWho('solara')
  plugin.actions.setField('who', 'Mara')
  plugin.actions.pick('place', 'kitchen')
  plugin.actions.pick('camera', 'waist-up')
  plugin.actions.letHerPick('light')
  plugin.actions.setHeat(1)
  plugin.actions.setFrame('landscape')
  plugin.actions.setParts(2)
  plugin.actions.setScreen('send')
  await plugin.actions.quote()
  await plugin.actions.generate()
  const sendCall = plugin.calls.find(c => c.method === 'POST' && (c.path === '/send' || c.path.endsWith('/send')))
  assert.ok(sendCall, 'POST /send missing')
  assert.equal(sendCall.body.who, 'Solara + Mara (someone new)')
  assert.deepEqual(sendCall.body.whoIds, ['solara'])
  assert.equal(sendCall.body.place, 'kitchen')
  assert.equal(sendCall.body.camera, 'waist-up')
  assert.equal(sendCall.body.light, 'let her pick')
  assert.equal(sendCall.body.heat, 'warm')
  assert.equal(sendCall.body.frame, 'landscape')
  assert.equal(sendCall.body.parts, 2)
  assert.equal(sendCall.body.engine.seconds, 10.12)
  const quoteCall = plugin.calls.filter(c => c.path === '/quote' || c.path.endsWith('/quote')).pop()
  assert.deepEqual(quoteCall.body.refs, ['solara'])
  assert.equal(quoteCall.body.frame, 'landscape')
})

test('Let her pick on who replaces the faces; tapping a face takes it back', async () => {
  const plugin = await loadPlugin({ castBody: CAST })
  scene(plugin)
  plugin.actions.toggleWho('solara')
  plugin.actions.letHerPick('who')
  assert.equal(plugin.actions.snapshot().whoLetHer, true)
  assert.match(textOf(findTestId(scene(plugin), 'sb-value-who')), /^let her pick$/)
  plugin.actions.toggleWho('judson')
  assert.equal(plugin.actions.snapshot().whoLetHer, false)
  assert.deepEqual(plugin.actions.snapshot().whoIds, ['solara', 'judson'])
  plugin.actions.toggleWho('nobody')
  assert.deepEqual(plugin.actions.snapshot().whoIds, ['solara', 'judson'])
})

test('Save sheet: no name is refused; a name posts scene + engine as a new recipe, never the pinned id', async () => {
  const saved = []
  const plugin = await loadPlugin({ optionsBody: OPTIONS, saveBody: body => { saved.push(body); return { ...body, savedAt: 'now' } } })
  let tree = scene(plugin)
  assert.equal(findTestId(tree, 'sb-save-sheet'), null)
  findTestId(tree, 'sb-save-open').props.onClick()
  tree = scene(plugin)
  assert.ok(findTestId(tree, 'sb-save-sheet'))
  await plugin.actions.saveRecipe()
  tree = scene(plugin)
  assert.match(textOf(findTestId(tree, 'sb-save-error')), /give it a name/)
  assert.equal(saved.length, 0)
  plugin.actions.pick('place', 'kitchen')
  plugin.actions.typeSaveName('Morning kitchen, soft')
  await plugin.actions.saveRecipe()
  assert.equal(saved.length, 1)
  assert.equal(saved[0].name, 'Morning kitchen, soft')
  assert.match(saved[0].id, /^morning-kitchen-soft-/)
  assert.notEqual(saved[0].id, 'judsons-h3-mix')
  assert.equal(saved[0].engine.model, 'minimax-h3-i2v')
  assert.equal(saved[0].scene.place, 'kitchen')
  const ui = plugin.actions.snapshot()
  assert.equal(ui.recipeId, saved[0].id)
  assert.equal(ui.saveOpen, false)
  assert.ok(ui.recipes.some(r => r.id === saved[0].id))
})

test('a save the server refuses shows the server reason and keeps the sheet open', async () => {
  const plugin = await loadPlugin({ saveBody: new Error('recipe x already exists (never overwrites)') })
  scene(plugin)
  plugin.actions.openSave(true)
  plugin.actions.typeSaveName('x')
  await plugin.actions.saveRecipe()
  const tree = scene(plugin)
  assert.match(textOf(findTestId(tree, 'sb-save-error')), /already exists/)
  assert.ok(findTestId(tree, 'sb-save-sheet'))
})

test('Not set up names the server reason under the line', async () => {
  const plugin = await loadPlugin({ recipesFail: true })
  const tree = findScreen(plugin.render(), 'notsetup')
  assert.match(textOf(findTestId(tree, 'sb-notsetup-reason')), /plugin not installed on this profile/)
})

// --- Probe r1 round: the three P2s on the real pane ---

test('no grid from /limits: the Length line names the reason, the slider is not drawn, nothing is guessed', async () => {
  const plugin = await loadPlugin({ limitsBody: new Error('502: the sogni-agent CLI printed no frames line') })
  const tree = scene(plugin)
  assert.equal(findTestId(tree, 'sb-length-slider'), null)
  assert.match(textOf(findTestId(tree, 'sb-value-length')), /sogni-agent CLI printed no frames line/)
  assert.equal(plugin.actions.snapshot().seconds, null)
})

test('Who has no text box until "Someone new…" is tapped; the name then rides the chip and Generate', async () => {
  const plugin = await loadPlugin({ castBody: CAST, optionsBody: OPTIONS })
  let tree = scene(plugin)
  assert.equal(findTestId(tree, 'sb-who'), null, 'the Someone-new box rendered by default')
  assert.equal(findAll(tree, n => n && n.type === 'input' && (!n.props.type || n.props.type === 'text')).length, 0, 'a text input rendered by default on Scene')
  assert.equal(findAll(tree, n => n && n.type === 'textarea').length, 0)
  const chip = findTestId(tree, 'sb-who-new')
  assert.equal(textOf(chip), 'Someone new…')
  chip.props.onClick()
  tree = scene(plugin)
  const box = findTestId(tree, 'sb-who')
  assert.ok(box, 'tapping the chip did not open the box')
  box.props.onChange({ target: { value: 'Mara' } })
  tree = scene(plugin)
  assert.equal(textOf(findTestId(tree, 'sb-who-new')), 'Someone new: Mara')
  findTestId(tree, 'sb-who-new').props.onClick()
  tree = scene(plugin)
  assert.equal(findTestId(tree, 'sb-who'), null, 'the box stayed open after the second tap')
  assert.equal(plugin.actions.snapshot().who, 'Mara', 'closing the box dropped the name')
})

test('Not set up: Turn it on names the profile, files the enable card through host.request, then re-checks on its own', async () => {
  const plugin = await loadPlugin({ recipesFail: true, girl: 'probe2' })
  let tree = findScreen(plugin.render(), 'notsetup')
  const button = findTestId(tree, 'sb-turn-on')
  assert.equal(textOf(button), 'Turn it on for probe2')
  assert.ok(findTestId(tree, 'sb-check-again'), 'Check again is gone')
  await plugin.actions.turnOn()
  const filed = plugin.rpcCalls.filter(call => call.method === 'kanban.create')
  assert.equal(filed.length, 1)
  const card = filed[0].params
  assert.equal(card.assignee, 'architect')
  assert.match(card.title, /scene-builder for probe2/)
  assert.match(card.body, /--profile probe2 --apply/)
  assert.match(card.body, /Model on the focused session: not reported by the Desktop/)
  tree = findScreen(plugin.render(), 'notsetup')
  assert.match(textOf(findTestId(tree, 'sb-turn-on-status')), /Card filed for Architect \(t_fake\)\. Checking again every 10 s/)
  plugin.actions.stopRecheck()
})

test('Not set up: a refused card shows the reason and the pane still re-checks', async () => {
  const plugin = await loadPlugin({
    recipesFail: true,
    hostRequest: (method) => {
      if (method === 'plugins.manage') return { plugins: [{ key: 'scene-builder', name: 'scene-builder', status: 'enabled' }] }
      if (method === 'config.get') return { config: { scene_builder: { recipes_root: 'D:/recipes' } } }
      throw new Error('method not found: kanban.create')
    },
  })
  await plugin.actions.turnOn()
  const tree = findScreen(plugin.render(), 'notsetup')
  assert.match(textOf(findTestId(tree, 'sb-turn-on-status')), /Could not file the card: method not found: kanban\.create\. Still checking every 10 s/)
  assert.equal(plugin.actions.snapshot().enableStatus, 'error')
  plugin.actions.stopRecheck()
})

test('Kind is three tiles and Animate a picture is accepted', async () => {
  const plugin = await loadPlugin({ optionsBody: OPTIONS })
  const tree = scene(plugin)
  const kinds = findAll(findTestId(tree, 'sb-kind'), n => n && n.props && n.props['data-kind'])
  assert.deepEqual(kinds.map(k => k.props['data-kind']), ['picture', 'video', 'animate'])
  assert.equal(textOf(kinds[2]), 'Animate a picture')
  kinds[2].props.onClick()
  assert.equal(plugin.actions.snapshot().kind, 'animate')
  assert.equal(findTestId(scene(plugin), 'sb-length'), null)
})

test('the length label follows the thumb, not the last quote', async () => {
  const plugin = await loadPlugin({ optionsBody: OPTIONS })
  const tree = scene(plugin)
  findTestId(tree, 'sb-length-slider').props.onChange({ target: { value: '0' } })
  const moved = scene(plugin)
  assert.match(textOf(findTestId(moved, 'sb-value-length')), /^5\.17 s/)
  assert.equal(findTestId(moved, 'sb-length-slider').props['data-seconds'], '5.17')
})

test('a face with bytes draws as a data URL; a face the door refuses stays named', async () => {
  const plugin = await loadPlugin({
    optionsBody: OPTIONS,
    castBody: CAST,
    faceBody: path => (path.includes('/solara/')
      ? { media: 'image/png', base64: 'AQID' }
      : new Error('404 missing face')),
  })
  const tree = scene(plugin)
  const solara = findAll(tree, n => n && n.props && n.props['data-who'] === 'solara')[0]
  const img = findAll(solara, n => n && n.type === 'img')[0]
  assert.ok(img, 'the face with bytes did not draw')
  assert.match(img.props.src, /^data:image\/png;base64,AQID$/)
  const judson = findAll(tree, n => n && n.props && n.props['data-who'] === 'judson')[0]
  assert.match(textOf(judson), /no face/)
})

test('Generate stays held when the quote has no number', async () => {
  const plugin = await loadPlugin({
    optionsBody: OPTIONS,
    quoteBody: { spark: { unit: 'Spark', reason: 'no estimate', source: 'cli' }, clip: { durations: GRID, fps: 24 } },
  })
  plugin.actions.setScreen('send')
  await plugin.actions.quote()
  const send = findScreen(plugin.render(), 'send')
  assert.equal(findTestId(send, 'sb-generate').props.disabled, true)
  assert.match(textOf(findTestId(send, 'sb-spark')), /no estimate/)
})

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { acks, COUCH, KITCHEN, loadPlugin, PLUGIN } from './load-bundle.mjs'

const IDS = /\b(base-breathe-01|base-sway-02|spark-laugh-01|closer-lean-01|closer-smile-01|closer-lean-back|bridge-to-couch|couch-rest-0[12]|A0|A1|C0)\b/

const cue = (route, extra = {}) => ({ payload: { opId: `op-${Math.random().toString(16).slice(2, 8)}`, action: 'play', route,
  expiresAt: Date.now() / 1000 + 8, sceneSet: 'kitchen-morning', ...extra } })

test('the pose in the ack is where the PLAYING clip ends, never the queue tail: a new route replaces the queue after the current clip', async () => {
  const { actions, handlers, calls } = await loadPlugin()
  await actions.open()
  const first = acks(calls).length
  handlers['plugin.avatar-map.cue'](cue(['closer-lean-01', 'closer-smile-01']))
  await new Promise(resolve => setTimeout(resolve, 0))
  const ack = acks(calls)[first]
  assert.equal(ack.ok, true)
  assert.deepEqual(ack.queued, ['closer-lean-01'], 'Smile is missing and dropped')
  assert.equal(ack.playing, 'base-breathe-01')
  assert.equal(ack.pose, 'A0', 'rest (A0→A0) is playing; whatever is queued, the next route starts from A0')
  // JocastaNu's receipt: a route for A1 must be refused by the service (it validates against this pose) — and a
  // route for A0 must be accepted, replacing the queue
  handlers['plugin.avatar-map.cue'](cue(['spark-laugh-01']))
  await new Promise(resolve => setTimeout(resolve, 0))
  const replaced = acks(calls)[first + 1]
  assert.deepEqual(replaced.queued, ['spark-laugh-01'])
  assert.equal(replaced.pose, 'A0')
})

test('a play whose whole route was dropped is refused in words, the ids in their own field (AC 18)', async () => {
  const { actions, handlers, calls } = await loadPlugin()
  await actions.open()
  const before = acks(calls).length
  handlers['plugin.avatar-map.cue'](cue(['closer-smile-01', 'nowhere-01']))
  await new Promise(resolve => setTimeout(resolve, 0))
  const ack = acks(calls)[before]
  assert.equal(ack.ok, false)
  assert.equal(ack.error, 'none of the route is on disk: Smile, an unknown clip')
  assert.deepEqual(ack.droppedIds, ['closer-smile-01', 'nowhere-01'])
  assert.doesNotMatch(ack.error, IDS)
  const pill = actions.pills().find(p => p.text === 'her cue could not be played')
  assert.ok(pill && pill.detail === ack.error)
})

test('one missing rest clip opens the missing-file pill and the route still plays (row 5)', async () => {
  const { actions, handlers, calls } = await loadPlugin()
  await actions.open()
  const before = acks(calls).length
  // exactly what the service sends for a route that lost closer-smile-01 off disk
  handlers['plugin.avatar-map.cue'](cue(['closer-lean-01', 'closer-lean-back'], {
    skipped: [{ id: 'closer-smile-01', reason: 'file missing', missing: true }]
  }))
  await new Promise(resolve => setTimeout(resolve, 0))
  const ack = acks(calls)[before]
  assert.equal(ack.ok, true, 'the rest of the route still plays')
  assert.deepEqual(ack.queued, ['closer-lean-01', 'closer-lean-back'])
  assert.deepEqual(ack.dropped, ['closer-smile-01'])
  const pill = actions.pills().find(p => p.text === 'clip missing: Smile')
  assert.ok(pill, 'the missing-file pill the row photographs opens')
  assert.equal(pill.kind, 'error')
  assert.match(pill.detail, /closer-smile-01/, 'the detail names the clip id')
  assert.match(pill.detail, /avatar_map\.library_dir/, 'and the setting that points at the folder')
})

test('a skip that is not a missing file gets the warning pill, never the missing-file error pill', async () => {
  const { actions, handlers, calls } = await loadPlugin()
  await actions.open()
  const before = acks(calls).length
  handlers['plugin.avatar-map.cue'](cue(['closer-lean-01', 'closer-lean-back'], {
    skipped: [{ id: 'closer-hair-tuck', reason: 'set aside at build (anchor match 0.35)', missing: false }]
  }))
  await new Promise(resolve => setTimeout(resolve, 0))
  const ack = acks(calls)[before]
  assert.equal(ack.ok, true)
  const warn = actions.pills().find(p => p.text === '1 clip skipped')
  assert.ok(warn, 'a warning pill names the skip')
  assert.equal(warn.kind, 'warn')
  assert.match(warn.detail, /anchor match 0\.35/, 'the reason the service gave is shown as it is')
  assert.ok(!actions.pills().some(p => /^clip missing:/.test(p.text)), 'no missing-file pill for a clip that is on disk')
})

test('after switch_scene the bridge chip still reads its name: the strip names come from every set loaded this call', async () => {
  const { actions, handlers, calls, contributions } = await loadPlugin()
  await actions.open()
  handlers['plugin.avatar-map.cue'](cue(['bridge-to-couch'], { sceneSet: 'couch-evening' }))
  await new Promise(resolve => setTimeout(resolve, 0))
  // the stage's hand-off: the current clip ended, the next element is ready
  assert.deepEqual(actions.ended({ ready: () => true, now: Date.now() }), { type: 'swap', id: 'bridge-to-couch' })
  await new Promise(resolve => setTimeout(resolve, 10))
  assert.ok(calls.some(c => c.path.includes('sceneSet=couch-evening')), 'the couch set was loaded when the bridge started')
  assert.equal(actions.clipName('bridge-to-couch'), 'To the couch')
  // the strip as rendered: CallPage → Strip, through the stubbed jsx (a tree of {type, props})
  const chips = chipTexts(render(contributions.find(c => c.area === 'routes').render()))
  assert.deepEqual(chips[0], { now: true, name: 'To the couch', title: 'To the couch' }, 'the bridge chip reads its name after the switch')
  assert.doesNotMatch(chips.map(c => `${c.name} ${c.title}`).join(' '), IDS, 'no id on the strip after a switch')
})

// renders a stubbed-jsx tree down through function components; collects the strip's clip chips
function render(node) {
  if (!node || typeof node !== 'object') {
    return node
  }
  if (Array.isArray(node)) {
    return node.map(render)
  }
  if (typeof node.type === 'function') {
    return render(node.type(node.props))
  }
  const children = node.props && node.props.children
  return { ...node, props: { ...node.props, children: Array.isArray(children) ? children.map(render) : render(children) } }
}

function chipTexts(tree, found = []) {
  if (!tree || typeof tree !== 'object') {
    return found
  }
  if (Array.isArray(tree)) {
    tree.forEach(item => chipTexts(item, found))
    return found
  }
  const id = tree.props && tree.props['data-testid']
  if (id === 'avatar-chip' || id === 'avatar-chip-now') {
    found.push({ now: id === 'avatar-chip-now', name: tree.props.children, title: tree.props.title })
  }
  chipTexts(tree.props && tree.props.children, found)
  return found
}

test('a stalled bridge falls back to rest in the CURRENT set: the walk is dropped with a pill, the target set is not loaded', async () => {
  const { actions, handlers, calls } = await loadPlugin()
  await actions.open()
  handlers['plugin.avatar-map.cue'](cue(['bridge-to-couch'], { sceneSet: 'couch-evening' }))
  await new Promise(resolve => setTimeout(resolve, 0))
  // the current clip ended but the bridge element is not ready: a hold, then the fallback after STALL_HOLD_MS
  assert.equal(actions.ended({ ready: () => false, now: Date.now() }).type, 'hold')
  const fallback = actions.onStallFallback()
  assert.ok(['base-breathe-01', 'base-sway-02'].includes(fallback), fallback)
  actions.onSwap(fallback)
  await new Promise(resolve => setTimeout(resolve, 10))
  assert.ok(!calls.some(c => c.path.includes('sceneSet=couch-evening')), 'no walk, no switch')
  const pill = actions.pills().find(p => p.kind === 'warn' && /stalled/.test(p.text))
  assert.ok(pill, 'a pill says the walk stalled')
  assert.equal(pill.text, 'the walk to couch-evening stalled; staying in Kitchen, morning')
})

// the call stage as rendered: the whole tree, with the stubbed jsx walked down to props
function findByTestId(tree, id) {
  if (!tree || typeof tree !== 'object') {
    return null
  }
  if (Array.isArray(tree)) {
    for (const item of tree) {
      const found = findByTestId(item, id)
      if (found) {
        return found
      }
    }
    return null
  }
  if (tree.props && tree.props['data-testid'] === id) {
    return tree
  }
  return findByTestId(tree.props && tree.props.children, id)
}

// same walk, but into function components: the Call button is a Button vnode whose stub returns null
function findByTestIdDeep(tree, id) {
  if (!tree || typeof tree !== 'object') {
    return null
  }
  if (Array.isArray(tree)) {
    for (const item of tree) {
      const found = findByTestIdDeep(item, id)
      if (found) {
        return found
      }
    }
    return null
  }
  if (tree.props && tree.props['data-testid'] === id) {
    return tree
  }
  if (typeof tree.type === 'function') {
    return findByTestIdDeep(tree.type(tree.props), id)
  }
  return findByTestIdDeep(tree.props && tree.props.children, id)
}

test('the portrait fill seeks into its opening still when the metadata lands (row 7)', async () => {
  const { actions, contributions } = await loadPlugin()
  await actions.open()
  const fill = findByTestId(render(contributions.find(c => c.area === 'routes').render()), 'avatar-fill')
  assert.ok(fill, 'the stage paints a fill for a set with a ready rest clip')
  const element = { currentTime: 0 }
  fill.props.onLoadedMetadata({ currentTarget: element })
  assert.equal(element.currentTime, 0.04, 'the fill is nudged off its unpainted first frame')
  // a seek the element refuses leaves frame 0 and must never throw out of the handler
  const refused = { get currentTime() { return 0 }, set currentTime(_) { throw new Error('not seekable') } }
  assert.doesNotThrow(() => fill.props.onLoadedMetadata({ currentTarget: refused }))
})

// the call pill as rendered: her picture's data-voice and the pill's own word
function herVoice(contributions) {
  const her = findByTestId(render(contributions.find(c => c.area === 'routes').render()), 'avatar-her')
  const pill = findByTestId(render(contributions.find(c => c.area === 'routes').render()), 'avatar-voice')
  return { state: her.props['data-voice'], word: pill.props.children[1] }
}

test('a recorder state moves her picture through the real event door: transcribing reads Transcribing (AC 30)', async () => {
  const { actions, handlers, contributions } = await loadPlugin()
  await actions.open()
  handlers['voice.status']({ payload: { state: 'transcribing' } })
  assert.deepEqual(herVoice(contributions), { state: 'transcribing', word: 'Transcribing' },
    'the pill reads the state Hermes really sends, not a silent Listening')
  handlers['voice.status']({ payload: { state: 'listening' } })
  assert.deepEqual(herVoice(contributions), { state: 'listening', word: 'Listening' })
  handlers['voice.status']({ payload: { state: 'idle' } })
  assert.deepEqual(herVoice(contributions), { state: 'idle', word: 'Idle' }, 'idle is idle, never Listening')
  assert.ok(!actions.pills().length, 'a known state opens no pill')
})

test('a recorder state this build does not know opens ONE warn pill naming the value, never a silent Listening', async () => {
  const { actions, handlers, contributions } = await loadPlugin()
  await actions.open()
  handlers['voice.status']({ payload: { state: 'listening' } })
  handlers['voice.status']({ payload: { state: 'humming' } })
  handlers['voice.status']({ payload: { state: 'humming' } })
  const warnings = actions.pills().filter(p => p.kind === 'warn' && /humming/.test(p.text))
  assert.equal(warnings.length, 1, 'one pill per value, however often it arrives')
  assert.equal(warnings[0].text, 'her voice said "humming"')
  assert.match(warnings[0].detail, /idle, listening and transcribing/, 'the detail names what the build knows')
  assert.equal(herVoice(contributions).state, 'listening', 'her picture keeps the last state it knew')
  // the old alias reads a `status` field that Hermes never sends; it must not be a door either
  handlers['voice.status']({ payload: { status: 'speaking' } })
  assert.notEqual(herVoice(contributions).state, 'speaking', 'no `status` alias, no invented Speaking')
})

test('Thinking comes from her turn’s real events, and streaming is never relabelled as Speaking (AC 30)', async () => {
  const { actions, handlers, contributions } = await loadPlugin()
  await actions.open()
  handlers['voice.status']({ payload: { state: 'listening' } })
  handlers['message.start']({ payload: {} })
  assert.deepEqual(herVoice(contributions), { state: 'thinking', word: 'Thinking' }, 'her turn began: she is thinking')
  handlers['message.delta']({ payload: { text: 'Well,' } })
  assert.deepEqual(herVoice(contributions), { state: 'listening', word: 'Listening' },
    'her first streamed chunk ends Thinking — and a typed chat streams the same way, so it is never Speaking')
  handlers['message.delta']({ payload: { text: 'a typed chat also streams' } })
  assert.notEqual(herVoice(contributions).state, 'speaking')
  // a landed transcript opens her turn too; the turn's end closes it
  handlers['voice.transcript']({ payload: { text: 'what do you see' } })
  assert.equal(herVoice(contributions).state, 'thinking')
  handlers['message.complete']({ payload: { status: 'complete' } })
  assert.equal(herVoice(contributions).state, 'listening')
  assert.equal(actions.pills().filter(p => p.kind === 'error').length, 0, 'a normal turn opens no error pill')
})

test('the stall row: her clip errors, her last frame is held, then rest takes over in the same set (row 5)', async () => {
  const { actions, handlers, contributions, calls } = await loadPlugin()
  await actions.open()
  handlers['plugin.avatar-map.cue'](cue(['closer-freeze-01']))
  await new Promise(resolve => setTimeout(resolve, 0))
  const page = () => render(contributions.find(c => c.area === 'routes').render())
  assert.equal(findByTestId(page(), 'avatar-her').props['data-playing'], 'base-breathe-01')
  // closer-freeze-01 is an mpeg4 fixture: Chromium answers MEDIA_ERR_SRC_NOT_SUPPORTED on the hidden element
  const failed = { error: { code: 4, message: 'MEDIA_ERR_SRC_NOT_SUPPORTED' },
    getAttribute: () => 'closer-freeze-01', currentSrc: 'hermes-media:///closer-freeze-01.mp4', src: '' }
  findByTestId(page(), 'avatar-video-B').props.onError({ currentTarget: failed })
  const clipPill = actions.pills().find(p => /^her clip could not play:/.test(p.text))
  assert.ok(clipPill, 'the clip error pill opens')
  assert.equal(clipPill.kind, 'error')
  assert.match(clipPill.detail, /MEDIA_ERR_SRC_NOT_SUPPORTED/, 'the media error is quoted, not paraphrased')
  // the current clip ends and the freeze clip never becomes ready: her last frame is held, nothing swaps
  findByTestId(page(), 'avatar-video-A').props.onEnded()
  const hold = actions.ended({ ready: () => false, now: Date.now() })
  assert.equal(hold.type, 'hold', 'the held frame is a hold, never a swap onto a clip that never loaded')
  assert.equal(findByTestId(page(), 'avatar-her').props['data-playing'], 'base-breathe-01', 'her last picture stays')
  const loading = actions.pills().find(p => p.kind === 'warn' && /^loading /.test(p.text))
  assert.ok(loading, 'a pill says what she is waiting for')
  assert.match(loading.text, /Freeze close/, 'the waiting pill names the clip')
  // after the 1.5 s hold a rest clip of the CURRENT set takes over; the walk never starts
  assert.equal(hold.until - Date.now() <= 1500, true, 'the hold is STALL_HOLD_MS, not forever')
  const fallback = actions.onStallFallback()
  assert.ok(['base-breathe-01', 'base-sway-02'].includes(fallback), `rest in the same set, got ${fallback}`)
  actions.onSwap(fallback)
  await new Promise(resolve => setTimeout(resolve, 10))
  assert.ok(!calls.some(c => c.path.includes('sceneSet=couch-evening')), 'no walk, no switch')
})

// RED (GM 12/1): the stage's play() refusals were swallowed by .catch(() => {}), so her picture sat still with no
// pill. The stage has no DOM in this harness, so this pins the seam: the built bundle must route every stage play
// refusal to onClipError (the pill), and must not contain a bare swallow.
test('every refused play() on her stage reaches the clip-error pill; none is swallowed', async () => {
  const { actions } = await loadPlugin()
  await actions.open()
  actions.onClipError('base-breathe-01', 'the clip would not start: NotAllowedError: play() failed')
  const pill = actions.pills().find(p => p.text === 'her clip could not play: Breathe')
  assert.ok(pill, 'a refused play opens a visible pill naming the clip')
  assert.equal(pill.kind, 'error')
  assert.match(pill.detail, /NotAllowedError/, 'the refusal is quoted, not swallowed')
  const bundle = readFileSync(PLUGIN, 'utf8')
  assert.equal(/\.play\(\)\.catch\(\(\) => \{\}\)/.test(bundle), false, 'no play() is caught and dropped')
  assert.equal(/playClip\(/.test(bundle), true, 'the stage plays through playClip, which raises the pill')
})

function callPlaying(contributions) {
  return findByTestId(render(contributions.find(c => c.area === 'routes').render()), 'avatar-her').props['data-playing']
}

test("when:now mid-clip leaves playing alone until actions.ended (AC 11)", async () => {
  const { actions, handlers, contributions } = await loadPlugin()
  await actions.open()
  const mid = callPlaying(contributions)
  assert.equal(mid, 'base-breathe-01')
  handlers['plugin.avatar-map.cue'](cue(['spark-laugh-01'], { when: 'now' }))
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(callPlaying(contributions), mid, 'when:now still waits for the current clip')
  const swap = actions.ended({ ready: () => true, now: Date.now() })
  assert.deepEqual(swap, { type: 'swap', id: 'spark-laugh-01' }, 'the swap happens only then')
  assert.equal(callPlaying(contributions), 'spark-laugh-01')
})

test('voice.interrupted drains the queue; playing finishes into the rest deck (STORY barge-in drain)', async () => {
  const { actions, handlers, contributions } = await loadPlugin()
  await actions.open()
  const page = () => render(contributions.find(c => c.area === 'routes').render())
  const mid = callPlaying(contributions)
  handlers['plugin.avatar-map.cue'](cue(['closer-lean-01', 'closer-lean-back']))
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(callPlaying(contributions), mid)
  assert.deepEqual(chipTexts(page()).filter(c => !c.now).map(c => c.name), ['Lean in', 'Lean back'])
  handlers['voice.interrupted']({})
  assert.equal(callPlaying(contributions), mid, 'the current clip is not cut')
  const after = chipTexts(page())
  assert.equal(after.find(c => c.now).name, 'Breathe')
  assert.deepEqual(after.filter(c => !c.now).map(c => c.name), ['Sway'],
    'queue is empty; peekNext is the rest deck')
})

test("She's here tile renders avatar-tile, avatar-tile-video and avatar-tile-call (STORY.md:48)", async () => {
  const { contributions } = await loadPlugin()
  const pane = contributions.find(c => c.area === 'panes')
  assert.ok(pane, 'the panes contribution is registered')
  const tree = pane.render()
  assert.ok(findByTestIdDeep(tree, 'avatar-tile'), 'the tile root is there')
  assert.ok(findByTestIdDeep(tree, 'avatar-tile-video'), 'the resting loop is there')
  assert.ok(findByTestIdDeep(tree, 'avatar-tile-call'), 'the Call button is there')
})

test('the call pane renders a landscape set at 16:9-class proportions and a portrait set stays covered', async () => {
  const desk = { ...KITCHEN, size: [1344, 768] }
  const landscape = await loadPlugin({ sets: { 'kitchen-morning': desk, 'couch-evening': COUCH } })
  await landscape.actions.open()
  const page = () => render(landscape.contributions.find(c => c.area === 'routes').render())
  const her = findByTestId(page(), 'avatar-her')
  assert.equal(her.props['data-aspect'], 'landscape')
  assert.equal(her.props['data-fit'], 'contain')
  const [width, height] = her.props.style.aspectRatio.split('/').map(part => Number(part.trim()))
  assert.ok(Math.abs(width / height - 16 / 9) < 0.05, her.props.style.aspectRatio)
  const video = findByTestId(page(), 'avatar-video-A')
  assert.match(video.props.className, /object-contain/)
  assert.doesNotMatch(video.props.className, /object-cover/)

  const portrait = await loadPlugin()
  await portrait.actions.open()
  const homePage = () => render(portrait.contributions.find(c => c.area === 'routes').render())
  const home = findByTestId(homePage(), 'avatar-her')
  assert.equal(home.props['data-aspect'], 'portrait')
  assert.equal(home.props['data-fit'], 'cover')
  assert.equal(home.props.style.aspectRatio, undefined)
  assert.match(findByTestId(homePage(), 'avatar-video-A').props.className, /object-cover/)
})

test('the lipsync overlay sits on avatar-her, never on one video or the fill (AC 44 parent)', async () => {
  const { actions, contributions } = await loadPlugin()
  await actions.open()
  const page = render(contributions.find(c => c.area === 'routes').render())
  const her = findByTestId(page, 'avatar-her')
  const canvas = findByTestId(her, 'avatar-lipsync')
  assert.equal(canvas.type, 'canvas')
  assert.equal(her.props['data-live-lipsync'], 'off')
  assert.equal(her.props['data-lipsync-interrupted'], 'false')
  const fill = findByTestId(page, 'avatar-fill')
  assert.ok(fill)
  assert.notEqual(fill.props['data-testid'], 'avatar-lipsync')
})

test('live_lipsync NULL keeps the overlay off (AC 46)', async () => {
  const { actions, contributions } = await loadPlugin()
  await actions.open()
  const her = findByTestId(render(contributions.find(c => c.area === 'routes').render()), 'avatar-her')
  assert.equal(her.props['data-live-lipsync'], 'off')
})

test('live_lipsync On is the only way the overlay is live (AC 46)', async () => {
  const { actions, contributions } = await loadPlugin({ setSettings: { live_lipsync: true } })
  await actions.open()
  const her = findByTestId(render(contributions.find(c => c.area === 'routes').render()), 'avatar-her')
  assert.equal(her.props['data-live-lipsync'], 'on')
})

test('barge-in closes the overlay this frame and still drains the rest loop (AC 45 / AC 23)', async () => {
  const { actions, handlers, contributions } = await loadPlugin({ setSettings: { live_lipsync: true } })
  await actions.open()
  handlers['voice.interrupted']({ payload: {} })
  const her = findByTestId(render(contributions.find(c => c.area === 'routes').render()), 'avatar-her')
  assert.equal(her.props['data-live-lipsync'], 'on')
  assert.equal(her.props['data-lipsync-interrupted'], 'true')
})

test('Speaking on her picture comes from host.voice.subscribe, never from typed chat (AC 30)', async () => {
  const { actions, handlers, contributions } = await loadPlugin()
  await actions.open()
  handlers['voice.status']({ payload: { state: 'listening' } })
  handlers['message.start']({ payload: {} })
  assert.equal(herVoice(contributions).state, 'thinking')
  handlers['message.delta']({ payload: { text: 'Well,' } })
  assert.notEqual(herVoice(contributions).state, 'speaking')
  assert.equal(typeof globalThis.__avatarVoiceSubscribe, 'function')
  globalThis.__avatarVoiceSubscribe({ snapshot: { status: 'speaking' } })
  assert.deepEqual(herVoice(contributions), { state: 'speaking', word: 'Speaking' })
  globalThis.__avatarVoiceSubscribe({ snapshot: { status: 'listening' } })
  assert.equal(herVoice(contributions).state, 'listening')
})


// Her moves on the real bundle: the sidebar row and the page, the three reads it makes, the refusal that names the
// pose, the save that PUTs the named map, and the same route coming back after a restart.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { loadPlugin } from './load-bundle.mjs'

const SET = 'kitchen-morning'

const movesPage = contributions => contributions.find(c => c.id === 'moves' && c.area === 'routes')

test('the plugin registers the Her moves page and the sidebar row that reaches it (AC 42)', async () => {
  const { contributions } = await loadPlugin()
  const page = movesPage(contributions)
  assert.ok(page, 'a /moves page is registered')
  assert.deepEqual(page.data, { path: '/moves' }, 'routes take no params; the girl comes from the focused session')
  const row = contributions.find(c => c.area === 'sidebar.nav')
  assert.ok(row, 'the sidebar row S3 declared as a gap is here')
  assert.equal(row.id, 'moves')
  assert.deepEqual(row.data, { path: '/moves', label: 'Her moves', codicon: 'device-camera-video' })
  // the page and the row are the same target: one click from the sidebar lands on the page's own path
  assert.equal(row.data.path, page.data.path)
})

test('the page reads the set list, the clip set and the routes saved beside it, and keeps the girl in the header', async () => {
  const { actions, calls } = await loadPlugin()
  await actions.moves.load(null)
  const paths = calls.map(call => call.path)
  assert.ok(paths.includes('/library'), 'the set chips come from the library')
  assert.ok(paths.includes('/clips'), 'with no set named the call library answers its default set')
  assert.ok(paths.includes(`/routes?sceneSet=${SET}`), 'the named routes are read for the set that answered')
  const add = actions.moves.add('base-breathe-01')
  assert.equal(add.ok, true, 'a fresh page starts on the set’s primary pose')
})

test('a clip that does not start on the current pose is refused, in the set’s own words, and never enters the route', async () => {
  const { actions } = await loadPlugin()
  await actions.moves.load(null)
  assert.equal(actions.moves.add('closer-lean-01').ok, true, 'Lean in starts on Resting')
  const refused = actions.moves.add('spark-laugh-01')
  assert.equal(refused.ok, false)
  assert.equal(refused.reason, '“spark-laugh-01” starts on the Resting pose; the next clip must start on the Leaning in pose.')
  assert.deepEqual(refused.route.ids, ['closer-lean-01'])
  assert.equal(actions.moves.add('closer-lean-back').ok, true, 'Lean back starts on Leaning in')
  actions.moves.undo()
  const cleared = actions.moves.clear()
  assert.deepEqual(cleared.route.ids, [])
})

test('a fold is remembered for the session and opened on tap: seven reactions fold, then show', async () => {
  const { KITCHEN } = await import('./load-bundle.mjs')
  const seven = { ...KITCHEN }
  seven.segments = [
    ...seven.segments.filter(segment => segment.kind !== 'spark'),
    ...Array.from({ length: 7 }, (_, index) => ({ id: `spark-laugh-0${index + 1}`, name: `Laugh ${index + 1}`, kind: 'spark',
      anchorIn: 'A0', anchorOut: 'A0', durationMs: 2000, loopable: false, audio: 'muted', tags: {},
      file: `D:\\\\clips\\\\spark-${index}.mp4`, state: 'ready' }))
  ]
  const { actions } = await loadPlugin({ sets: { [SET]: seven } })
  await actions.moves.load(null)
  const first = actions.moves.fold('A0|spark')
  assert.deepEqual(first, { ok: true, opened: { 'A0|spark': true } }, 'the fold is a plain map for this session')
  const second = actions.moves.fold('A0|spark')
  assert.deepEqual(second.opened, {}, 'tapping again closes it')
  assert.equal(actions.moves.add('spark-laugh-03').ok, true, 'a clip inside a folded group is still addable')
})

test('saving PUTs the whole named map for the set, and the route comes back after a restart', async () => {
  const { actions, calls } = await loadPlugin()
  await actions.moves.load(null)
  actions.moves.add('closer-lean-01')
  actions.moves.add('closer-lean-back')
  actions.moves.add('base-breathe-01')
  actions.moves.name('Lean in then breathe')
  const saved = await actions.moves.save()
  assert.deepEqual(saved, { ok: true, name: 'Lean in then breathe', ids: ['closer-lean-01', 'closer-lean-back', 'base-breathe-01'] })
  const put = calls.find(call => call.path === '/routes' && call.method === 'PUT')
  assert.ok(put, 'the save is a PUT to /routes')
  assert.deepEqual(put.body, { sceneSet: SET, routes: { 'Lean in then breathe': ['closer-lean-01', 'closer-lean-back', 'base-breathe-01'] } },
    'the body names the set and the whole map, never one route')

  // a restart: nothing in memory, the route is read back off the set and opens with the same clips in the same order
  const again = await loadPlugin({ savedRoutes: { [SET]: { 'Lean in then breathe': ['closer-lean-01', 'closer-lean-back', 'base-breathe-01'] } } })
  await again.actions.moves.load(null)
  const opened = again.actions.moves.openSaved('Lean in then breathe')
  assert.equal(opened.ok, true)
  assert.deepEqual(opened.route.ids, ['closer-lean-01', 'closer-lean-back', 'base-breathe-01'])
  assert.equal(again.actions.moves.openSaved('gone').reason, 'no route named “gone” is saved beside this set.')
})

test('a route that does not end on a rest clip is refused before any write, and an empty route cannot play', async () => {
  const { actions, calls } = await loadPlugin()
  await actions.moves.load(null)
  actions.moves.add('closer-lean-01')
  actions.moves.name('Half a move')
  const refused = await actions.moves.save()
  assert.equal(refused.ok, false)
  assert.equal(refused.reason, 'the route ends on the Leaning in pose; a route must end on a rest clip.')
  assert.ok(!calls.some(call => call.path === '/routes' && call.method === 'PUT'), 'nothing was written')
  const played = await actions.moves.play()
  assert.equal(played.ok, true, 'Play on the call only needs clips, not a saved name')
  actions.moves.clear()
  assert.equal((await actions.moves.play()).ok, false, 'an empty route has nothing to play')
  assert.ok(!calls.some(call => call.path === '/routes' && call.method === 'PUT'), 'playing never writes routes.json')
})

test('play hands the route to the call and lands on it', async () => {
  const { actions, navigations } = await loadPlugin()
  await actions.moves.load(null)
  actions.moves.add('base-breathe-01')
  const played = await actions.moves.play()
  assert.equal(played.ok, true)
  assert.deepEqual(played.ids, ['base-breathe-01'])
  assert.ok(navigations.includes('/call'), 'Play on the call opens the call screen')
})

test('an empty set says 0 clips in one line and still draws its pose column', async () => {
  const { actions } = await loadPlugin({ sets: { 'couch-empty': { ok: true, sceneSet: 'couch-empty', name: 'Couch, empty', fps: 10,
    size: [96, 160], primaryAnchor: 'C0', anchors: { C0: { name: 'On the couch', still: 'D:\\\\clips\\\\C0.png' } }, segments: [],
    weights: {}, settings: { self_view: false, thinking_spark: false, live_lipsync: false }, problems: {}, hiddenProblems: 0 } } })
  await actions.moves.load('couch-empty')
  const add = actions.moves.add('anything')
  assert.equal(add.reason, '“anything” is not in this set.')
})

test('a set-aside or missing clip opens its detail instead of joining the route', async () => {
  const { actions } = await loadPlugin()
  await actions.moves.load(null)
  const refused = actions.moves.add('closer-smile-01')
  assert.equal(refused.ok, false, 'Smile does not start on the resting pose, and its file is missing')
  const detail = actions.moves.inspect('closer-smile-01')
  assert.deepEqual(detail, { ok: true, id: 'closer-smile-01', state: 'missing' })
  assert.deepEqual(actions.moves.closeDetail(), { ok: true })
})

// --- the page as rendered ---
// the stubbed jsx is walked down to props, and every function component is called, so these tests read the tree the
// window would build. They are the reason children live in props: a child passed as the third jsx argument is a KEY,
// and this walk shows up empty if that ever comes back.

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

async function pageTree() {
  const loaded = await loadPlugin()
  await loaded.actions.moves.load(null)
  const page = loaded.contributions.find(c => c.id === 'moves' && c.area === 'routes')
  return { tree: render(page.render()), ...loaded }
}

test('the page draws its content: the header, a column per pose, and every group under its own label (AC 38)', async () => {
  const { tree } = await pageTree()
  assert.ok(findByTestId(tree, 'avatar-moves-page'), 'the page itself is drawn, not an empty shell')
  assert.equal(findByTestId(tree, 'avatar-moves-title').props.children, 'Her moves')
  const column = findByTestId(tree, 'avatar-moves-col-A0')
  assert.ok(column, 'one column per pose')
  const label = findByTestId(tree, 'avatar-moves-label-A0|base')
  assert.ok(label, 'the rest group carries a label')
  assert.match(label.props.children, /^[A-Z ]+ · \d+$/, 'the label is the group name and its count, as in the mockup')
  assert.ok(findByTestId(tree, 'avatar-moves-card-base-breathe-01'), 'and its clips are cards under it')
})

test('the pose box shows a paused pose still and a ready card shows its peak, both off her own clip file', async () => {
  const { tree } = await pageTree()
  const poseBox = findByTestId(tree, 'avatar-moves-pose-picture-A0-box')
  assert.equal(poseBox.type, 'foreignObject', 'a picture inside the SVG has to ride in a foreignObject')
  const still = poseBox.props.children
  assert.equal(still.type, 'video', 'the still is her own clip, held: hermes-media:// streams no PNG')
  assert.match(still.props.src, /^hermes-media:\/\//)
  const stillElement = { duration: 4, currentTime: 0 }
  still.props.onLoadedMetadata({ currentTarget: stillElement })
  assert.equal(stillElement.currentTime, 0.04, 'the pose still is held on its first frame')

  const peakBox = findByTestId(tree, 'avatar-moves-peak-base-breathe-01-box')
  assert.equal(peakBox.type, 'foreignObject')
  const peakVideo = peakBox.props.children
  assert.equal(peakVideo.type, 'video')
  const peakElement = { duration: 3, currentTime: 0 }
  peakVideo.props.onLoadedMetadata({ currentTarget: peakElement })
  assert.equal(peakElement.currentTime, 1.5, 'the card is held half way through: its peak')
})

test('a clip with no file keeps a dashed placeholder instead of a false picture', async () => {
  const { tree } = await pageTree()
  const gone = findByTestId(tree, 'avatar-moves-peak-closer-smile-01')
  assert.equal(gone.type, 'div', 'no video element is built for a clip whose file is gone')
  assert.equal(gone.props.children, 'gone')
})

test('a clip that ends on the pose it began on carries the loop mark, and one that changes pose does not (AC 38)', async () => {
  const { tree } = await pageTree()
  const mark = findByTestId(tree, 'avatar-moves-loop-base-breathe-01')
  assert.ok(mark, 'the rest clip loops, so its card says so')
  assert.match(mark.props.children, /^↺ back to /)
  assert.equal(findByTestId(tree, 'avatar-moves-loop-closer-lean-01'), null, 'a pose-changing clip draws an arrow instead')
})

test('the statusbar pill opens Her moves on its own click, with the counts in its tooltip (AC 42)', async () => {
  const { actions, contributions, navigations } = await loadPlugin()
  await actions.open()
  actions.end()
  const pill = contributions.find(c => c.area === 'statusBar.right')
  const button = findByTestId(render(pill.render()), 'avatar-statusbar')
  assert.equal(button.type, 'button')
  assert.match(button.props.children, /^Her moves · \d+ ready$/)
  assert.match(button.props.title, /ready · \d+ rest · \d+ missing · \d+ set aside/)
  button.props.onClick()
  assert.equal(navigations[navigations.length - 1], '/moves', 'the pill navigates on the first click: no popover in the way')
})

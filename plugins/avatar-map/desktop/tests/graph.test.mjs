// Her moves, the logic half. Pure functions over the set the call screen already loads, so the page's rules can
// be proven without a window: pose columns, a group folded past six, arrows routed through the gap, and the route
// builder that refuses a clip which does not start where the last one ended.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  appendClip, arrows, asideLine, canSave, cardAt, clearRoute, emptySetLine, endPose, FOLD_AT, graphSize,
  healthCounts, KIND_TITLE, labelAt, LANE, loadSavedRoute, needsShade, peakSeconds, poseColumns, poseStandIn,
  routeChips, savedRoute, startRoute, undoRoute
} from '../src/graph.mjs'

const clip = (id, kind, anchorIn, anchorOut, state = 'ready') =>
  ({ id, name: id, kind, anchorIn, anchorOut, durationMs: 3000, loopable: kind === 'base', state })

const SET = {
  sceneSet: 'kitchen-morning', name: 'Kitchen, morning', primaryAnchor: 'A0',
  anchors: {
    A0: { name: 'Resting', still: 'D:\\clips\\A0.png' },
    A1: { name: 'Leaning in', still: 'D:\\clips\\A1.png' },
    C0: { name: 'On the couch', still: 'D:\\clips\\C0.png' }
  },
  segments: [
    clip('base-breathe-01', 'base', 'A0', 'A0'),
    clip('base-sway-02', 'base', 'A0', 'A0'),
    ...Array.from({ length: 7 }, (_, index) => clip(`spark-laugh-0${index + 1}`, 'spark', 'A0', 'A0')),
    clip('closer-lean-01', 'closer', 'A0', 'A1'),
    clip('closer-smile-01', 'closer', 'A1', 'A1', 'missing'),
    clip('closer-lean-back', 'closer', 'A1', 'A0'),
    clip('bridge-to-couch', 'bridge', 'A0', 'C0')
  ]
}

const EMPTY = { sceneSet: 'couch-evening', name: 'Couch, evening', primaryAnchor: 'C0',
  anchors: { C0: { name: 'On the couch', still: 'D:\\clips\\C0.png' } }, segments: [] }

// --- the columns: every pose in its own column, every kind in its own group ---

test('a pose column holds the clips that start on it, grouped by kind, in the set’s own order', () => {
  const columns = poseColumns(SET, {})
  assert.deepEqual(columns.map(column => column.anchorId), ['A0', 'A1', 'C0'])
  assert.deepEqual(columns.map(column => column.name), ['Resting', 'Leaning in', 'On the couch'])
  const resting = columns[0]
  assert.deepEqual(resting.groups.map(group => group.kind), ['base', 'spark', 'closer', 'bridge'])
  assert.equal(resting.groups[0].label, KIND_TITLE.base)
  assert.equal(resting.groups[0].count, 2)
  // a clip that lands on another pose is not in that pose's column: it belongs to where it starts
  assert.deepEqual(columns[1].groups.map(group => group.kind), ['closer'])
  // sorted by name inside the group, so the page never moves under her between reads
  assert.deepEqual(columns[1].groups[0].clips.map(clip => clip.id), ['closer-lean-back', 'closer-smile-01'])
  // a pose with no clips still gets its column, named, so the arrow has somewhere to land
  assert.equal(columns[2].groups.length, 0)
  assert.equal(columns[2].empty, true)
})

test('a group past six folds, and opening it shows every clip (fold past 6)', () => {
  assert.equal(FOLD_AT, 6)
  const closed = poseColumns(SET, {})
  const sparks = closed[0].groups.find(group => group.kind === 'spark')
  assert.equal(sparks.count, 7)
  assert.equal(sparks.folded, true)
  assert.equal(sparks.clips.length, 0, 'folded shows the one row, not the clips')
  assert.equal(sparks.label, KIND_TITLE.spark, 'the fold row names the group the same way')
  assert.deepEqual(sparks.foldKey, 'A0|spark')
  const opened = poseColumns(SET, { 'A0|spark': true })
  const openSparks = opened[0].groups.find(group => group.kind === 'spark')
  assert.equal(openSparks.folded, false)
  assert.equal(openSparks.clips.length, 7)
  // six is not past six
  const six = poseColumns({ ...SET, segments: SET.segments.filter(segment => segment.id !== 'spark-laugh-07') }, {})
  assert.equal(six[0].groups.find(group => group.kind === 'spark').folded, false)
})

test('a missing clip is still in its column, marked, so her page can say why it will not play', () => {
  const smile = poseColumns(SET, {})[1].groups[0].clips.find(item => item.id === 'closer-smile-01')
  assert.equal(smile.id, 'closer-smile-01')
  assert.equal(smile.state, 'missing')
  assert.equal(smile.playable, false)
})

// --- the arrows: a pose change is drawn through the gap, a loop is marked on the card ---

test('an arrow leaves a clip that changes pose and lands on the pose column it ends on, routed through the gap', () => {
  const columns = poseColumns(SET, {})
  const list = arrows(SET, columns)
  const lean = list.find(arrow => arrow.from === 'closer-lean-01')
  assert.ok(lean, 'the lean-in clip changes pose, so it gets an arrow')
  assert.equal(lean.targetPose, 'A1')
  assert.equal(lean.to, 'A1')
  assert.match(lean.d, /^M[-\d.]+ [-\d.]+/)
  assert.doesNotMatch(lean.d, /NaN|undefined/)
  const gap = list.find(arrow => arrow.from === 'bridge-to-couch')
  assert.equal(gap.targetPose, 'C0')
  // a clip that ends where it started gets no arrow: the card carries the loop mark instead
  assert.ok(!list.some(arrow => arrow.from === 'base-breathe-01'))
  assert.equal(routeChips(SET, startRoute(SET))[0], undefined)
})

test('the graph is as wide as its columns and as tall as its longest one: never cards piled on each other', () => {
  const columns = poseColumns(SET, { 'A0|spark': true })
  const size = graphSize(columns)
  assert.ok(size.width >= columns.length * 120, `width ${size.width}`)
  const seen = []
  for (const column of columns) {
    for (const group of column.groups) {
      for (const item of group.clips) {
        const card = cardAt(columns, item.id)
        assert.ok(card, item.id)
        const clash = seen.find(other => overlap(other, card))
        assert.equal(clash, undefined, `${item.id} overlaps ${clash && clash.id}`)
        seen.push({ ...card, id: item.id })
      }
    }
  }
  assert.ok(size.height >= Math.max(...seen.map(card => card.y + card.h)))
})

const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h

// --- the route builder: RED rule 1, a clip that does not start on the pose is refused, with the reason ---

test('a route starts on the set’s primary pose and only takes a clip that starts where the last one ended', () => {
  const route = startRoute(SET)
  assert.deepEqual(route.ids, [])
  assert.equal(endPose(SET, route), 'A0')
  const first = appendClip(SET, route, 'closer-lean-01')
  assert.equal(first.ok, true)
  assert.deepEqual(first.route.ids, ['closer-lean-01'])
  assert.equal(endPose(SET, first.route), 'A1', 'the pose follows the clip’s last picture')
  // now she is leaning in: a clip that starts on the resting pose cannot come next
  const refused = appendClip(SET, first.route, 'spark-laugh-01')
  assert.equal(refused.ok, false)
  assert.equal(refused.reason, '“spark-laugh-01” starts on the Resting pose; the next clip must start on the Leaning in pose.')
  assert.deepEqual(refused.route.ids, ['closer-lean-01'], 'a refused clip never enters the route')
  // the reason names poses, never an engine id (AC 18)
  assert.doesNotMatch(refused.reason, /\bA[01]\b|\bC0\b/)
})

test('a clip that is missing, set aside or unknown is refused in words too', () => {
  const route = startRoute(SET)
  const leaning = appendClip(SET, route, 'closer-lean-01').route
  assert.equal(appendClip(SET, leaning, 'closer-smile-01').reason,
    '“closer-smile-01” is missing: its clip file is gone, so it cannot play.')
  const bad = { ...SET, segments: [...SET.segments, { ...clip('spark-old-01', 'spark', 'A0', 'A0'), state: 'rejected' }] }
  assert.equal(appendClip(bad, route, 'spark-old-01').reason,
    '“spark-old-01” was set aside: her last picture did not match the pose closely enough.')
  assert.equal(appendClip(SET, route, 'nowhere-01').reason, '“nowhere-01” is not in this set.')
  const empty = appendClip(SET, route, '')
  assert.equal(empty.ok, false)
  assert.equal(empty.reason, 'no clip was given.')
})

test('undo takes the last clip off, clear empties the route, and the pose walks back with it', () => {
  const route = appendClip(SET, startRoute(SET), 'closer-lean-01').route
  const back = undoRoute(SET, route)
  assert.deepEqual(back.ids, [])
  assert.equal(endPose(SET, back), 'A0')
  const two = appendClip(SET, route, 'closer-lean-back').route
  assert.deepEqual(two.ids, ['closer-lean-01', 'closer-lean-back'])
  assert.deepEqual(clearRoute().ids, [])
  assert.equal(undoRoute(SET, startRoute(SET)).ids.length, 0, 'undo on an empty route is a no-op, not an error')
})

test('a route must end on a rest clip before it may be named and saved', () => {
  const leaning = appendClip(SET, startRoute(SET), 'closer-lean-01').route
  assert.deepEqual(canSave(SET, leaning, 'Lean in then breathe'),
    { ok: false, reason: 'the route ends on the Leaning in pose; a route must end on a rest clip.' })
  assert.deepEqual(canSave(SET, leaning, ''),
    { ok: false, reason: 'give the route a name first.' })
  const good = appendClip(SET, appendClip(SET, leaning, 'closer-lean-back').route, 'base-breathe-01').route
  assert.deepEqual(canSave(SET, good, 'Lean in then breathe'),
    { ok: true, name: 'Lean in then breathe', ids: ['closer-lean-01', 'closer-lean-back', 'base-breathe-01'] })
})

test('the chips read clip names, and mark the clip that ends on the pose it started from', () => {
  const route = appendClip(SET, appendClip(SET, startRoute(SET), 'closer-lean-01').route, 'closer-lean-back').route
  const chips = routeChips(SET, route)
  assert.deepEqual(chips.map(chip => chip.name), ['closer-lean-01', 'closer-lean-back'])
  assert.equal(chips[0].loop, false)
  assert.equal(routeChips(SET, appendClip(SET, startRoute(SET), 'base-breathe-01').route)[0].loop, true)
})

// --- RED rule 3: a saved route round-trips ---

test('a saved route round-trips: what the editor saved is what the page reads back, in the same order', () => {
  const route = appendClip(SET, appendClip(SET, startRoute(SET), 'closer-lean-01').route, 'closer-lean-back').route
  const saved = savedRoute(SET, route, 'Lean in then breathe')
  assert.deepEqual(saved, { name: 'Lean in then breathe', ids: ['closer-lean-01', 'closer-lean-back'] })
  // the server stores {name: [ids]}: reading it back gives the same chips, in the same order
  const fromDisk = { 'Lean in then breathe': ['closer-lean-01', 'closer-lean-back'] }
  const loaded = loadSavedRoute(SET, fromDisk, 'Lean in then breathe')
  assert.equal(loaded.ok, true)
  assert.deepEqual(loaded.route.ids, ['closer-lean-01', 'closer-lean-back'])
  assert.deepEqual(loaded.route.ids, saved.ids)
  assert.deepEqual(routeChips(SET, loaded.route).map(chip => chip.name), ['closer-lean-01', 'closer-lean-back'])
  assert.equal(endPose(SET, loaded.route), 'A0')
  // saving what was loaded writes the same file back
  assert.deepEqual(savedRoute(SET, loaded.route, 'Lean in then breathe'), saved)
  assert.equal(loadSavedRoute(SET, fromDisk, 'gone').reason, 'no route named “gone” is saved beside this set.')
  assert.equal(loadSavedRoute(SET, { broken: ['nowhere-01'] }, 'broken').reason,
    'the saved route “broken” names “nowhere-01”, which this set does not have.')
})

// --- RED rule 4: the empty set ---

test('an empty set says so in one line, and its page has nothing to draw', () => {
  assert.equal(emptySetLine(EMPTY), 'Couch, evening: 0 clips')
  assert.equal(emptySetLine(SET), null)
  const columns = poseColumns(EMPTY, {})
  assert.equal(columns.length, 1, 'the pose is still a column, so the page is not blank')
  assert.equal(columns[0].groups.length, 0)
  assert.deepEqual(arrows(EMPTY, columns), [])
  // an empty set has no clip to start a route with, and says why
  const route = startRoute(EMPTY)
  assert.deepEqual(route.ids, [])
  assert.equal(endPose(EMPTY, route), 'C0')
  assert.equal(appendClip(EMPTY, route, 'anything').reason, '“anything” is not in this set.')
})

// the segments an arrow's `d` draws: M x0 y0 H gx V lane H tx V ty, every one of them axis-aligned
function segments(d) {
  const n = d.match(/-?\d+(?:\.\d+)?/g).map(Number)
  const [x0, y0, gapX, lane, toX, toY] = n
  return [
    { x1: x0, y1: y0, x2: gapX, y2: y0 },
    { x1: gapX, y1: y0, x2: gapX, y2: lane },
    { x1: gapX, y1: lane, x2: toX, y2: lane },
    { x1: toX, y1: lane, x2: toX, y2: toY }
  ]
}

function crossesCard(segment, card) {
  const insideX = (a, b) => Math.max(a, b) > card.x && Math.min(a, b) < card.x + card.w
  const insideY = (a, b) => Math.max(a, b) > card.y && Math.min(a, b) < card.y + card.h
  if (segment.y1 === segment.y2) {
    return insideY(segment.y1, segment.y2) && insideX(segment.x1, segment.x2)
  }
  return insideX(segment.x1, segment.x2) && insideY(segment.y1, segment.y2)
}

test('a pose-changing arrow leaves the card, travels the clear lane under the pose boxes, and enters the bottom of the target pose box', () => {
  const columns = poseColumns(SET, {})
  const drawn = arrows(SET, columns)
  const target = columns.find(column => column.anchorId === 'A1')
  const intoA1 = drawn.find(path => path.to === 'A1')
  assert.ok(intoA1, 'the lean-in clip draws an arrow into Leaning in')
  const [, , gapX, lane, toX, toY] = intoA1.d.match(/-?\d+(?:\.\d+)?/g).map(Number)
  assert.equal(lane, LANE, 'the crossing runs along the lane under the pose boxes, never at the card’s own height')
  assert.equal(toY, target.head.y + target.head.h, 'the arrow meets the bottom of the pose box, not its middle')
  assert.equal(toX, target.head.x + target.head.w / 2, 'it enters the bottom of the box, level with its name')
  assert.ok(gapX > intoA1.fromPt.x, 'a forward arrow leaves through the gap on its right')
  assert.ok(lane > target.head.h, 'the lane clears the pose boxes')
})

test('no arrow crosses a card: every one goes round through the gaps and the lane', () => {
  const columns = poseColumns(SET, {})
  const drawn = arrows(SET, columns)
  assert.ok(drawn.length > 0, 'this set does have a pose-changing clip')
  const cards = SET.segments.map(segment => ({ id: segment.id, ...cardAt(columns, segment.id) }))
    .filter(card => card.x !== undefined)
  for (const path of drawn) {
    for (const segment of segments(path.d)) {
      for (const card of cards) {
        if (card.id === path.from) {
          continue
        }
        assert.ok(!crossesCard(segment, card),
          `${path.from} → ${path.to} runs across the card of ${card.id}: ${path.d}`)
      }
    }
  }
})

test('an arrow that crosses a whole pose column still travels the lane, never the card row of the column it skips', () => {
  const wide = {
    sceneSet: 'couch-evening', name: 'Couch, evening', primaryAnchor: 'A0',
    anchors: {
      A0: { name: 'Resting', still: null },
      A1: { name: 'Leaning in', still: null },
      C0: { name: 'On the couch', still: null }
    },
    segments: [
      clip('base-breathe-01', 'base', 'A0', 'A0'),
      clip('base-sway-02', 'base', 'A0', 'A0'),
      clip('bridge-to-couch', 'bridge', 'A0', 'C0'),
      clip('closer-lean-back', 'closer', 'A1', 'A0')
    ]
  }
  const columns = poseColumns(wide, {})
  assert.deepEqual(columns.map(column => column.anchorId), ['A0', 'A1', 'C0'], 'three pose columns, as in the mockup')
  const drawn = arrows(wide, columns)
  const bridge = drawn.find(path => path.from === 'bridge-to-couch')
  assert.ok(bridge, 'the walk to the couch draws an arrow two columns across')
  const cards = wide.segments.map(segment => ({ id: segment.id, ...cardAt(columns, segment.id) }))
    .filter(card => card.x !== undefined)
  for (const segment of segments(bridge.d)) {
    for (const card of cards) {
      if (card.id === bridge.from) {
        continue
      }
      assert.ok(!crossesCard(segment, card), `the walk runs across the card of ${card.id}: ${bridge.d}`)
    }
  }
  // and it lands on the couch pose box, at the bottom, in the middle
  const couch = columns.find(column => column.anchorId === 'C0')
  assert.equal(bridge.toPt.y, couch.head.y + couch.head.h)
  assert.equal(bridge.toPt.x, couch.head.x + couch.head.w / 2)
})

test('every group is labelled with its count, above its cards (DESIGN §4)', () => {
  const columns = poseColumns(SET, {})
  const label = labelAt(columns, 'A0|base')
  assert.ok(label, 'the rest group under Resting has a label row')
  assert.equal(label.text, `${KIND_TITLE.base} · 2`, 'the label carries the group’s count')
  const card = cardAt(columns, 'base-breathe-01')
  assert.ok(label.y + label.h <= card.y, 'the label sits above the first card of its group, never over it')
})

test('a card’s peak picture is the frame half way through the clip', () => {
  assert.equal(peakSeconds({ durationMs: 3000 }), 1.5)
  assert.equal(peakSeconds({ durationMs: 0 }), 0, 'a clip with no length asks for its first frame, not NaN')
  assert.equal(peakSeconds(null), 0)
})

test('a set-aside clip names the score and the bar, and a missing file says the file is gone', () => {
  assert.equal(asideLine({ name: 'Hair tuck', state: 'rejected', anchorMatch: 0.35 }, 'Leaning in', 0.92),
    'Hair tuck: set aside when the set was built. Its last picture matched the "Leaning in" pose at 0.35; the bar is avatar_map.anchor_match_min 0.92.')
  assert.match(asideLine({ name: 'Smile', state: 'missing', anchorMatch: null }, 'Leaning in', null), /file is missing/)
})

test('the page can count ready, set aside and missing, and find a ready clip whose first frame is the pose', () => {
  assert.deepEqual(healthCounts(SET.segments), { ready: 12, aside: 0, missing: 1 })
  assert.equal(poseStandIn(SET.segments, 'A0').id, 'base-breathe-01')
  assert.equal(poseStandIn(SET.segments, 'missing-pose'), null)
})

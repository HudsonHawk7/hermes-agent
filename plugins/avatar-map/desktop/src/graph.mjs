// Her moves, the logic half: the pose columns, the kind groups folded past six, the arrows a pose change draws
// through the gap, and the route builder that refuses a clip which does not start where the last one ended.
// Pure functions over the set the call screen already loads (/clips), so the page's rules are proven by
// `node --test` without a window. Nothing here stores anything: the route being built lives in memory while the
// page is open, and the only thing that is saved is a named route, on the set's own routes.json through /routes.
export const FOLD_AT = 6

export const KIND_ORDER = ['base', 'spark', 'closer', 'bridge', 'enter', 'exit']
export const KIND_LABEL = {
  base: 'a rest',
  spark: 'a reaction',
  closer: 'a move that changes pose',
  bridge: 'a walk to another set',
  enter: 'an entrance',
  exit: 'an exit'
}

// the short names a group label and a fold row use (DESIGN §4: "Reactions (8) ▸ show all")
export const KIND_TITLE = {
  base: 'Rest clips', spark: 'Reactions', closer: 'Moves', bridge: 'Walks', enter: 'Entrances', exit: 'Exits'
}

// geometry: a column per pose, a card per clip, a gap between columns that the arrows are routed through, and the
// clear band under the pose boxes (LANE_Y) that an arrow travels along when it has to cross other columns
const COL_W = 268
const PAD = 10
const HEAD_H = 56
const LANE_GAP = 12
const CARD_H = 58
const CARD_GAP = 10
const GROUP_GAP = 12
const FOLD_H = 30
const LABEL_H = 16

export const LANE = HEAD_H + LANE_GAP / 2

export function poseName(set, anchorId) {
  const anchor = set && set.anchors ? set.anchors[anchorId] : null
  return anchor && anchor.name ? anchor.name : String(anchorId)
}

// the primary pose first (the one she rests on), then the rest in the set's own order
export function poseOrder(set) {
  const ids = Object.keys((set && set.anchors) || {})
  const primary = set && set.primaryAnchor
  return ids.includes(primary) ? [primary, ...ids.filter(id => id !== primary)] : ids
}

export function foldKey(anchorId, kind) {
  return `${anchorId}|${kind}`
}

function clipRow(set, segment) {
  return {
    id: segment.id, name: segment.name, kind: segment.kind, state: segment.state,
    playable: segment.state === 'ready',
    loop: segment.anchorIn === segment.anchorOut,
    anchorIn: segment.anchorIn, anchorOut: segment.anchorOut,
    // the page draws the clip's own peak picture off this file, so the card has to carry it
    file: segment.file, durationMs: segment.durationMs, anchorMatch: segment.anchorMatch
  }
}

// One column per pose, the clips that START there grouped by kind in KIND_ORDER. A group past FOLD_AT folds to one
// row until it is opened (opened is a plain object keyed by foldKey); a folded group stays in place so the column
// keeps its shape. A pose with nothing in it is still a column: an arrow needs somewhere to land.
export function poseColumns(set, opened = {}) {
  const segments = (set && set.segments) || []
  return poseOrder(set).map(anchorId => {
    const mine = segments.filter(segment => segment.anchorIn === anchorId)
    const groups = KIND_ORDER.filter(kind => mine.some(segment => segment.kind === kind)).map(kind => {
      const rows = mine.filter(segment => segment.kind === kind).map(segment => clipRow(set, segment))
        .sort((a, b) => String(a.name).localeCompare(String(b.name)))
      const key = foldKey(anchorId, kind)
      const folded = rows.length > FOLD_AT && !opened[key]
      return { kind, label: KIND_TITLE[kind], count: rows.length, foldKey: key, folded, clips: folded ? [] : rows }
    })
    return {
      anchorId, name: poseName(set, anchorId), still: set.anchors[anchorId].still,
      primary: anchorId === (set && set.primaryAnchor), clips: mine.length, empty: mine.length === 0, groups
    }
  })
}

// Where every card sits. Shared by graphSize, cardAt, labelAt and arrows so the picture and the paths never disagree.
function layout(columns) {
  const cards = new Map()
  const folds = new Map()
  const labels = new Map()
  columns.forEach((column, index) => {
    const x = index * COL_W + PAD
    const w = COL_W - 2 * PAD
    let y = HEAD_H + LANE_GAP
    for (const group of column.groups) {
      labels.set(group.foldKey, { key: group.foldKey, x, y, w, h: LABEL_H, anchorId: column.anchorId,
        kind: group.kind, count: group.count, text: `${group.label} · ${group.count}` })
      y += LABEL_H
      if (group.folded) {
        folds.set(group.foldKey, { key: group.foldKey, x, y, w, h: FOLD_H, anchorId: column.anchorId, label: group.label, count: group.count })
        y += FOLD_H + GROUP_GAP
        continue
      }
      for (const item of group.clips) {
        cards.set(item.id, { id: item.id, x, y, w, h: CARD_H, anchorId: column.anchorId, kind: group.kind })
        y += CARD_H + CARD_GAP
      }
      y += GROUP_GAP
    }
    column.head = { x, y: 0, w, h: HEAD_H }
    column.height = Math.max(y, HEAD_H + CARD_H)
  })
  return {
    cards, folds, labels,
    width: Math.max(columns.length * COL_W, COL_W),
    height: Math.max(0, ...columns.map(column => column.height))
  }
}

export function graphSize(columns) {
  const laid = layout(columns)
  return { width: laid.width, height: laid.height }
}

export function cardAt(columns, clipId) {
  return layout(columns).cards.get(clipId) || null
}

// where a folded group's one row sits, so the row and the cards can never be laid out by two different rules
export function foldAt(columns, foldKey) {
  return layout(columns).folds.get(foldKey) || null
}

// where a group's label sits (DESIGN §4: "each group under a small label with its count")
export function labelAt(columns, foldKey) {
  return layout(columns).labels.get(foldKey) || null
}

// The peak picture a card shows: the frame half way through the clip. /clips carries the length, not a still, so the
// page pauses the clip at its middle — which is what §11.7's "peak still" means, and what §5.7 already does for the
// call screen's blurred fill.
export function peakSeconds(segment) {
  const ms = Number(segment && segment.durationMs)
  return Number.isFinite(ms) && ms > 0 ? ms / 2000 : 0
}

// A clip that ends on another pose draws an arrow from its card, out into the gap beside it, down (or up) to the
// clear band under the pose boxes, across that band, and into the bottom of the pose it lands on. Travelling along
// the band is what keeps the line off the cards of any column it crosses (DESIGN §4: "never across a card").
// A clip that ends where it started draws no arrow: its card carries the loop mark instead.
export function arrows(set, columns) {
  const laid = layout(columns)
  const byPose = new Map(columns.map((column, index) => [column.anchorId, { index, head: column.head }]))
  const list = []
  columns.forEach((column, index) => {
    for (const group of column.groups) {
      for (const item of group.clips) {
        if (item.anchorOut === item.anchorIn) {
          continue
        }
        const card = laid.cards.get(item.id)
        const target = byPose.get(item.anchorOut)
        if (!card || !target) {
          continue
        }
        const forward = target.index > index
        const edgeX = forward ? card.x + card.w : card.x
        const gapX = forward ? edgeX + PAD / 2 : edgeX - PAD / 2
        const fromY = card.y + card.h / 2
        const toX = target.head.x + target.head.w / 2
        const toY = target.head.y + target.head.h
        list.push({
          from: item.id, to: item.anchorOut, targetPose: item.anchorOut, playable: item.playable,
          fromPt: { x: edgeX, y: fromY }, toPt: { x: toX, y: toY }, lane: LANE,
          d: `M${edgeX} ${fromY} H${gapX} V${LANE} H${toX} V${toY}`
        })
      }
    }
  })
  return list
}

// --- the route being built: in memory only, never a setting ---

export function startRoute(set) {
  return { ids: [], pose: (set && set.primaryAnchor) || null }
}

export function endPose(set, route) {
  return route && route.pose ? route.pose : (set && set.primaryAnchor) || null
}

function poseAfter(set, ids) {
  let pose = (set && set.primaryAnchor) || null
  for (const id of ids) {
    const segment = ((set && set.segments) || []).find(item => item.id === id)
    if (!segment) {
      return pose
    }
    pose = segment.anchorOut
  }
  return pose
}

const REFUSED = {
  missing: segment => `“${segment.id}” is missing: its clip file is gone, so it cannot play.`,
  rejected: segment => `“${segment.id}” was set aside: her last picture did not match the pose closely enough.`
}

// The one rule the whole page turns on: the next clip must start where the last one ended. A clip that does not is
// refused with the reason, in the set's own pose names, and never enters the route.
export function appendClip(set, route, clipId) {
  const current = route || startRoute(set)
  if (!clipId) {
    return { ok: false, route: current, reason: 'no clip was given.' }
  }
  const segment = ((set && set.segments) || []).find(item => item.id === clipId)
  if (!segment) {
    return { ok: false, route: current, reason: `“${clipId}” is not in this set.` }
  }
  if (segment.state !== 'ready') {
    return { ok: false, route: current, reason: (REFUSED[segment.state] || REFUSED.missing)(segment) }
  }
  const pose = endPose(set, current)
  if (segment.anchorIn !== pose) {
    return { ok: false, route: current,
      reason: `“${segment.id}” starts on the ${poseName(set, segment.anchorIn)} pose; the next clip must start on the ${poseName(set, pose)} pose.` }
  }
  const ids = [...current.ids, segment.id]
  return { ok: true, route: { ids, pose: segment.anchorOut }, reason: null }
}

export function undoRoute(set, route) {
  const ids = (route ? route.ids : []).slice(0, -1)
  return { ids, pose: poseAfter(set, ids) }
}

export function clearRoute() {
  return { ids: [], pose: null }
}

export function routeChips(set, route) {
  return ((route && route.ids) || []).map(id => {
    const segment = ((set && set.segments) || []).find(item => item.id === id)
    return segment
      ? { id, name: segment.name, kind: segment.kind, loop: segment.anchorIn === segment.anchorOut, playable: segment.state === 'ready' }
      : { id, name: id, kind: null, loop: false, playable: false }
  })
}

// Saving asks two questions: a name, and that the route ends on a rest clip (the set's own rule, mirrored here so
// the page can say it before a round trip; the server checks again and refuses).
export function canSave(set, route, name) {
  const ids = (route && route.ids) || []
  const trimmed = (name || '').trim()
  if (!trimmed) {
    return { ok: false, reason: 'give the route a name first.' }
  }
  if (!ids.length) {
    return { ok: false, reason: 'the route has no clips yet.' }
  }
  const last = ((set && set.segments) || []).find(item => item.id === ids[ids.length - 1])
  if (!last || last.kind !== 'base') {
    return { ok: false, reason: `the route ends on the ${poseName(set, endPose(set, route))} pose; a route must end on a rest clip.` }
  }
  return { ok: true, name: trimmed, ids }
}

export function savedRoute(set, route, name) {
  return { name: (name || '').trim(), ids: [...((route && route.ids) || [])] }
}

// What the server keeps is {name: [ids]}: loading one back must give the same clips in the same order, or say
// exactly what is wrong with it.
export function loadSavedRoute(set, routes, name) {
  const ids = routes && Array.isArray(routes[name]) ? routes[name] : null
  if (!ids) {
    return { ok: false, reason: `no route named “${name}” is saved beside this set.` }
  }
  let pose = (set && set.primaryAnchor) || null
  for (const id of ids) {
    const segment = ((set && set.segments) || []).find(item => item.id === id)
    if (!segment) {
      return { ok: false, reason: `the saved route “${name}” names “${id}”, which this set does not have.` }
    }
    if (segment.anchorIn !== pose) {
      return { ok: false, reason: `the saved route “${name}” goes to “${id}” from the ${poseName(set, pose)} pose, but that clip starts on the ${poseName(set, segment.anchorIn)} pose.` }
    }
    pose = segment.anchorOut
  }
  return { ok: true, route: { ids: [...ids], pose } }
}

export function emptySetLine(set) {
  return set && set.segments && set.segments.length === 0 ? `${set.name}: 0 clips` : null
}

export function needsShade(width, boxWidth) {
  return Number.isFinite(boxWidth) && boxWidth > 0 && width > boxWidth + 2
}

export function asideLine(segment, poseName, bar) {
  const name = segment && segment.name || 'This clip'
  if (!segment || segment.state === 'missing') {
    return `${name}: the file is missing. Rebuild the set or remove it from the list.`
  }
  const score = segment.anchorMatch == null || Number.isNaN(Number(segment.anchorMatch))
    ? 'unscored'
    : Number(segment.anchorMatch).toFixed(2)
  const pose = poseName || 'its'
  const barText = bar == null || Number.isNaN(Number(bar))
    ? 'avatar_map.anchor_match_min is not set'
    : `avatar_map.anchor_match_min ${Number(bar).toFixed(2)}`
  return `${name}: set aside when the set was built. Its last picture matched the "${pose}" pose at ${score}; the bar is ${barText}.`
}

export function healthCounts(segments) {
  const list = segments || []
  return {
    ready: list.filter(segment => segment.state === 'ready').length,
    aside: list.filter(segment => segment.state === 'rejected').length,
    missing: list.filter(segment => segment.state === 'missing').length
  }
}

export function poseStandIn(segments, anchorId) {
  return (segments || []).find(segment => segment && segment.state === 'ready' && segment.anchorIn === anchorId) || null
}

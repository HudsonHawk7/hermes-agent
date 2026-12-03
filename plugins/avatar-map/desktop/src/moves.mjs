// The Her moves page (/moves): every set, one column per pose, every clip grouped by kind under its pose, and the
// route being built beside them. The girl comes from the session she is focused on; the route takes no parameter
// (DESIGN §11.3). Everything here lives in memory while the page is open — the group fold is a plain map for this
// session only (§11.1) — and the one thing that is saved is a NAMED route, on the set's own routes.json through
// /routes, never a Hermes setting and never storage.
//
// Pictures without a still door: hermes-media:// streams audio and video only (media.mjs:1-4) and /clips carries no
// peak frame, so every picture here is a paused video. The pose box shows a ready clip that starts on that pose held
// at its first frame — which IS the pose still (§5.7) — and a card shows the clip held half way through, its peak
// (§11.7). A clip with no file, or one that was set aside, gets a dashed placeholder that says why, never a false
// picture.
import { atom, Button, Input, SIDEBAR_NAV_AREA, Tip, useValue } from '@hermes/plugin-sdk'
import { useEffect, useRef } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

export const MOVES_EMPTY_NOTE = 'Nothing is built for this set yet. Making a set runs off the call, on her plan, with no local GPU — you see the quote first.'
export const MOVES_MAKE_NOTE = 'Making a set runs off the call, so this button only says what is coming.'
export const MOVES_SAVED_NOTE = 'A saved route is checked again when it is saved: every clip must start where the last one ended, and the route must end on a rest clip.'
export const MOVES_NOTHING_TO_PLAY = 'there is nothing to play yet.'

export const $moves = atom({
  setId: null, set: null, sets: [], routes: {}, opened: {}, route: { ids: [], pose: null }, name: '',
  girl: '', message: null, note: null, error: null, loading: false, saving: false, boxWidth: null, detail: null
})

const patchMoves = changes => $moves.set({ ...$moves.get(), ...changes })
const failure = error => String((error && error.message) || error)

// The one writer for the page. Every rule it applies is in graph.mjs, so what the page does and what the tests
// prove cannot drift apart.
export function createMoves({ rest, navigate, play, girl }) {
  const state = () => $moves.get()
  const folds = {}

  async function load(setId = null) {
    patchMoves({ loading: true, error: null })
    try {
      const library = await rest('/library')
      const clips = await rest(setId ? `/clips?sceneSet=${encodeURIComponent(setId)}` : '/clips')
      const saved = await rest(`/routes?sceneSet=${encodeURIComponent(clips.sceneSet)}`)
      const opened = folds[clips.sceneSet] ? { ...folds[clips.sceneSet] } : {}
      patchMoves({ loading: false, error: null, sets: (library && library.sceneSets) || [], setId: clips.sceneSet,
        set: clips, routes: (saved && saved.routes) || {}, opened, route: startRoute(clips), name: '',
        message: null, note: null, detail: null, girl: (girl && girl()) || '' })
      return clips
    } catch (error) {
      patchMoves({ loading: false, error: failure(error) })
      return null
    }
  }

  return {
    load,
    select: setId => load(setId),
    fold: key => {
      const opened = { ...state().opened }
      if (opened[key]) {
        delete opened[key]
      } else {
        opened[key] = true
      }
      patchMoves({ opened })
      if (state().setId) {
        folds[state().setId] = { ...opened }
      }
      return { ok: true, opened }
    },
    add: clipId => {
      const { set, route } = state()
      if (!set) {
        return { ok: false, reason: 'no set is open yet.' }
      }
      const result = appendClip(set, route, clipId)
      patchMoves(result.ok ? { route: result.route, message: null } : { message: result.reason })
      return result
    },
    undo: () => {
      const route = undoRoute(state().set, state().route)
      patchMoves({ route, message: null })
      return { ok: true, route }
    },
    clear: () => {
      const route = clearRoute()
      patchMoves({ route, message: null })
      return { ok: true, route }
    },
    name: name => patchMoves({ name }),
    openSaved: name => {
      const { set, routes } = state()
      const loaded = loadSavedRoute(set, routes, name)
      patchMoves(loaded.ok ? { route: loaded.route, name, message: null, note: `Opened “${name}”.` }
        : { message: loaded.reason })
      return loaded
    },
    // saving is the only write the page makes: PUT the whole named map for this set, and show what came back
    save: async () => {
      const { set, route, name, routes } = state()
      const verdict = canSave(set, route, name)
      if (!verdict.ok) {
        patchMoves({ message: verdict.reason })
        return verdict
      }
      patchMoves({ saving: true, message: null })
      try {
        const answer = await rest('/routes', { method: 'PUT',
          body: { sceneSet: set.sceneSet, routes: { ...routes, [verdict.name]: verdict.ids } } })
        patchMoves({ saving: false, routes: (answer && answer.routes) || { ...routes, [verdict.name]: verdict.ids },
          note: `Saved “${verdict.name}”.` })
        return { ok: true, name: verdict.name, ids: verdict.ids }
      } catch (error) {
        patchMoves({ saving: false, error: failure(error) })
        return { ok: false, reason: failure(error) }
      }
    },
    play: async () => {
      const { route } = state()
      if (!route.ids.length) {
        patchMoves({ message: MOVES_NOTHING_TO_PLAY })
        return { ok: false }
      }
      await play(route.ids)
      navigate('/call')
      patchMoves({ message: null, note: 'Playing this route on the call.' })
      return { ok: true, ids: route.ids }
    },
    measure: width => patchMoves({ boxWidth: width }),
    inspect: id => {
      const set = state().set
      const segment = set && (set.segments || []).find(item => item.id === id)
      if (!segment) {
        return { ok: false, reason: 'that clip is not in this set.' }
      }
      patchMoves({ detail: id, message: null })
      return { ok: true, id, state: segment.state }
    },
    closeDetail: () => {
      patchMoves({ detail: null })
      return { ok: true }
    }
  }
}

// --- the page ---
//
// Children always ride in props (`children: [...]`), never as the third argument of jsx/jsxs: in react/jsx-runtime
// that argument is the KEY, so children passed there are dropped and the page renders empty.

export function MovesPage({ actions }) {
  const state = useValue($moves)
  const box = useRef(null)
  useEffect(() => {
    if (!state.set && !state.loading && !state.error) {
      actions.moves.load(null)
    }
  }, [])
  useEffect(() => {
    const element = box.current
    if (!element || typeof ResizeObserver === 'undefined') {
      return
    }
    const observer = new ResizeObserver(entries => {
      if (entries[0]) {
        actions.moves.measure(entries[0].contentRect.width)
      }
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [state.set])

  if (state.error) {
    return jsxs('div', { 'data-testid': 'avatar-moves-error', className: 'flex flex-col gap-2 p-4 text-xs',
      style: { color: 'var(--ui-red)' }, children: [
      jsx('b', { children: 'Her moves could not read this profile’s library.' }),
      jsx('span', { 'data-testid': 'avatar-moves-error-text', children: state.error }),
      jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-moves-retry',
        onClick: () => actions.moves.load(state.setId), children: 'Try again' })
    ] })
  }
  if (!state.set) {
    return jsx('p', { 'data-testid': 'avatar-moves-loading', className: 'p-4 text-xs text-(--ui-text-tertiary)',
      children: 'Reading her sets…' })
  }
  const columns = poseColumns(state.set, state.opened)
  return jsxs('div', { 'data-testid': 'avatar-moves-page', 'data-set': state.setId,
    className: 'flex h-full min-h-0 flex-col gap-2 p-2.5 text-xs', children: [
    jsx(MovesHeader, { state, actions }),
    jsx(MovesGraph, { state, actions, columns, box }),
    jsx(MovesLegend, {}),
    jsx(RouteEditor, { state, actions })
  ] })
}

function MovesHeader({ state, actions }) {
  const set = state.set
  const ready = set.segments.filter(segment => segment.state === 'ready').length
  const missing = set.segments.filter(segment => segment.state === 'missing').length
  const aside = set.segments.filter(segment => segment.state === 'rejected').length
  return jsxs('div', { 'data-testid': 'avatar-moves-header',
    className: 'flex flex-wrap items-center gap-1.5 border-b border-(--ui-stroke-tertiary) pb-2', children: [
    jsx('b', { 'data-testid': 'avatar-moves-title', className: 'text-sm text-foreground', children: 'Her moves' }),
    state.girl ? jsx('span', { 'data-testid': 'avatar-moves-girl', className: 'text-(--ui-text-tertiary)',
      children: `· ${state.girl}` }) : null,
    ...state.sets.map(item => jsx(Button, { size: 'sm', 'aria-pressed': item.id === set.sceneSet,
      variant: item.id === set.sceneSet ? 'secondary' : 'outline', 'data-testid': `avatar-moves-set-${item.id}`,
      onClick: () => actions.moves.select(item.id), children: item.name }, item.id)),
    jsx('span', { 'data-testid': 'avatar-moves-ready', 'data-count': ready,
      className: 'rounded-full border px-2 py-0.5 text-[0.7rem]',
      style: { borderColor: 'var(--ui-green)', color: 'var(--ui-green)' },
      children: `${ready} clip${ready === 1 ? '' : 's'} ready` }),
    jsx('span', { 'data-testid': 'avatar-moves-set-aside', 'data-count': aside,
      className: 'rounded-full border px-2 py-0.5 text-[0.7rem]',
      style: { borderColor: aside ? 'rgba(255,196,107,.6)' : 'var(--ui-stroke-tertiary)',
        color: aside ? 'var(--ui-yellow)' : 'var(--ui-text-tertiary)' },
      children: `${aside} set aside` }),
    jsx('span', { 'data-testid': 'avatar-moves-missing', 'data-count': missing,
      className: 'rounded-full border px-2 py-0.5 text-[0.7rem]',
      style: { borderColor: missing ? 'var(--ui-red)' : 'var(--ui-stroke-tertiary)',
        color: missing ? 'var(--ui-red)' : 'var(--ui-text-tertiary)' },
      children: `${missing} missing` }),
    jsx('span', { className: 'flex-1' }),
    jsx(Tip, { label: MOVES_MAKE_NOTE }, jsx('button', { type: 'button', 'data-testid': 'avatar-moves-make', disabled: true,
      className: 'inline-flex h-6 items-center rounded-full border px-2.5 text-[0.7rem] text-(--ui-text-tertiary)',
      children: 'Make this set' }))
  ] })
}

function MovesGraph({ state, actions, columns, box }) {
  const size = graphSize(columns)
  const paths = arrows(state.set, columns)
  const empty = emptySetLine(state.set)
  const shade = needsShade(size.width, state.boxWidth)
  return jsxs('div', { ref: box, 'data-testid': 'avatar-moves-graph-box',
    className: 'relative min-h-0 flex-1 overflow-auto rounded-md border border-(--ui-stroke-tertiary) bg-(--ui-surface-1)', children: [
    jsxs('svg', { 'data-testid': 'avatar-moves-graph', viewBox: `0 0 ${size.width} ${size.height}`,
      width: size.width, height: size.height, role: 'img',
      'aria-label': 'Her clips, one column per pose, grouped by kind', children: [
      ...columns.map(column => jsxs('g', { 'data-testid': `avatar-moves-col-${column.anchorId}`,
        'data-pose': column.anchorId, 'data-clips': column.clips, children: [
        jsx('rect', { x: column.head.x, y: 0, width: column.head.w, height: column.head.h, rx: 6,
          fill: 'color-mix(in srgb, var(--ui-accent) 10%, var(--ui-surface-2))',
          stroke: 'var(--ui-accent)', 'stroke-width': column.primary ? 1.5 : 1 }),
        jsx(FramePicture, { src: poseStillSrc(state.set, column.anchorId), at: 'start', width: 36, height: 52,
          box: { x: column.head.x + 6, y: 2 }, testid: `avatar-moves-pose-picture-${column.anchorId}`,
          label: `${column.name} still`, placeholder: '—' }),
        jsx('text', { x: column.head.x + 52, y: 24, fill: 'var(--ui-text-secondary)', 'font-size': 11,
          children: column.name }),
        jsx('text', { x: column.head.x + 52, y: 40, fill: 'var(--ui-text-tertiary)', 'font-size': 10,
          children: column.clips ? `${column.clips} clip${column.clips === 1 ? '' : 's'} start here` : 'no clips start here yet' }),
        ...column.groups.map(group => jsxs('g', { 'data-group': group.foldKey, 'data-count': group.count, children: [
          jsx('text', { 'data-testid': `avatar-moves-label-${group.foldKey}`, x: column.head.x + 2,
            y: groupLabelY(columns, group.foldKey), fill: 'var(--ui-text-tertiary)', 'font-size': 9.5,
            style: { letterSpacing: '.05em' }, children: groupLabelText(group) }),
          ...(group.folded
            ? [jsx(FoldRow, { group, columns, actions }, group.foldKey)]
            : group.clips.map(item => jsx(MoveCard, { item, state, actions }, item.id)))
        ] }, group.foldKey))
      ] }, column.anchorId)),
      ...paths.map(path => jsx('path', { 'data-testid': `avatar-moves-arrow-${path.from}`, d: path.d, fill: 'none',
        stroke: path.playable ? 'var(--ui-text-tertiary)' : 'var(--ui-red)', 'stroke-width': 1, 'stroke-dasharray': '4 3' }, path.from))
    ] }),
    empty ? jsxs('div', { 'data-testid': 'avatar-moves-empty',
      className: 'absolute inset-0 grid place-content-center gap-2 p-4 text-center', children: [
      jsx('b', { children: `${empty} — Make this set` }),
      jsx('span', { className: 'max-w-md text-(--ui-text-tertiary)', children: MOVES_EMPTY_NOTE }),
      jsx('button', { type: 'button', 'data-testid': 'avatar-moves-empty-make', disabled: true,
        className: 'mx-auto inline-flex h-6 items-center rounded-full border px-2.5 text-[0.7rem] text-(--ui-text-tertiary)',
        children: 'Make this set' })
    ] }) : null,
    shade ? jsx('span', { 'data-testid': 'avatar-moves-shade', 'aria-hidden': true,
      className: 'pointer-events-none absolute right-0 top-0 grid h-full w-10 place-content-center text-[0.65rem] text-(--ui-text-tertiary)',
      style: { background: 'linear-gradient(to right, transparent, var(--ui-surface-1))' }, children: 'scroll →' }) : null,
    state.detail ? jsx(AsideDetail, { state, actions }) : null
  ] })
}

// a group's label, in the shape the mockup uses: REACTIONS · 3, one row above the group it belongs to
function groupLabelText(group) {
  return `${String(group.label).toUpperCase()} · ${group.count}`
}

function groupLabelY(columns, key) {
  const label = labelAt(columns, key)
  return label ? label.y + 12 : 0
}

// The one picture component on this page. `at` is a number of seconds, 'start' (nudged to 0.04, because frame 0 is
// often unpainted) or 'end'. Inside the SVG it has to ride in a foreignObject; beside the route it is a plain video.
// A clip with no picture gets a dashed placeholder that says why, never a black box.
function FramePicture({ src, at, width, height, label, placeholder, testid, box }) {
  const place = event => {
    const node = event && event.currentTarget
    if (!node) {
      return
    }
    const duration = Math.max(0, Number(node.duration) || 0)
    const last = Math.max(0, duration - 0.08)
    const wanted = at === 'end' ? last : at === 'start' ? 0.04 : Math.max(0.04, Number(at) || 0)
    try {
      node.currentTime = last ? Math.min(wanted, last) : wanted
    } catch {
      // a clip that refuses the seek still shows its own first frame; never throw out of the handler
    }
  }
  const body = src
    ? jsx('video', { 'data-testid': testid, src, muted: true, playsInline: true, preload: 'auto',
      'aria-label': label, onLoadedMetadata: place,
      style: { width, height, display: 'block', objectFit: 'cover', borderRadius: 4,
        border: '1px solid var(--ui-stroke-tertiary)', background: 'var(--ui-surface-2)' } })
    : jsx('div', { 'data-testid': testid, 'aria-label': label,
      style: { width, height, display: 'grid', placeItems: 'center', padding: 2, borderRadius: 4, fontSize: 8,
        lineHeight: 1.15, textAlign: 'center', overflow: 'hidden', color: 'var(--ui-text-tertiary)',
        border: '1px dashed var(--ui-stroke-tertiary)' },
      children: placeholder || '—' })
  return box
    ? jsx('foreignObject', { x: box.x, y: box.y, width, height, 'data-testid': `${testid}-box`, children: body })
    : body
}

// a ready clip that starts on this pose, held at its first frame, is that pose's still (DESIGN §5.7)
function poseStillSrc(set, anchorId) {
  const standIn = poseStandIn((set && set.segments) || [], anchorId)
  return standIn && standIn.state === 'ready' ? mediaUrl(standIn.file) : ''
}

function AsideDetail({ state, actions }) {
  const set = state.set
  const segment = (set.segments || []).find(item => item.id === state.detail)
  if (!segment) {
    return null
  }
  const pose = (set.anchors || {})[segment.anchorOut] || {}
  const standIn = poseStandIn(set.segments, segment.anchorOut)
  const lastSrc = segment.state === 'missing' ? '' : mediaUrl(segment.file)
  const stillSrc = standIn && standIn.state === 'ready' ? mediaUrl(standIn.file) : ''
  return jsxs('div', { 'data-testid': 'avatar-moves-detail',
    className: 'absolute bottom-2 left-2 right-12 z-10 flex gap-3 rounded-md border border-dashed p-2',
    style: { borderColor: 'var(--ui-stroke-secondary)', background: 'var(--ui-surface-1)' }, children: [
    jsxs('div', { className: 'min-w-0 flex-1', children: [
      jsx('div', { 'data-testid': 'avatar-moves-score', className: 'text-[0.7rem]',
        children: asideLine(segment, pose.name, set.anchorMatchMin) }),
      jsx('button', { type: 'button', 'data-testid': 'avatar-moves-detail-close', className: 'mt-1 underline',
        onClick: () => actions.moves.closeDetail(), children: 'Close' })
    ] }),
    jsxs('div', { children: [
      jsx('div', { className: 'text-[0.65rem] text-(--ui-text-tertiary)', children: 'Her last picture' }),
      jsx(FramePicture, { src: lastSrc, at: 'end', width: 72, height: 120, testid: 'avatar-moves-last-picture',
        label: lastSrc ? segment.name : 'file missing — her last picture is not on disk',
        placeholder: 'file missing — her last picture is not on disk' })
    ] }),
    jsxs('div', { children: [
      jsx('div', { className: 'text-[0.65rem] text-(--ui-text-tertiary)', children: pose.name ? `${pose.name} still` : 'Pose still' }),
      jsx(FramePicture, { src: stillSrc, at: 'start', width: 72, height: 120, testid: 'avatar-moves-pose-picture',
        label: stillSrc ? (pose.name || 'pose') : 'no ready clip starts on this pose, so the still cannot play here',
        placeholder: 'no ready clip starts on this pose, so the still cannot play here' })
    ] })
  ] })
}

function FoldRow({ group, columns, actions }) {
  const row = foldAt(columns, group.foldKey)
  if (!row) {
    return null
  }
  return jsxs('g', { 'data-testid': `avatar-moves-fold-${group.foldKey}`, role: 'button', tabIndex: 0, 'aria-expanded': 'false',
    'aria-label': `${group.label} (${group.count}) show all`, onClick: () => actions.moves.fold(group.foldKey), children: [
    jsx('rect', { x: row.x, y: row.y, width: row.w, height: row.h, rx: 6, fill: 'var(--ui-surface-2)',
      stroke: 'var(--ui-stroke-tertiary)' }),
    jsx('text', { x: row.x + 10, y: row.y + 19, fill: 'var(--ui-text-secondary)', 'font-size': 11,
      children: `${group.label} (${group.count}) ▸ show all` })
  ] })
}

function MoveCard({ item, state, actions }) {
  const card = cardAt(poseColumns(state.set, state.opened), item.id)
  if (!card) {
    return null
  }
  const next = item.playable && item.anchorIn === endPose(state.set, state.route)
  const seconds = (Math.max(0.1, (item.durationMs || 0) / 1000)).toFixed(1)
  const line = item.state === 'ready'
    ? `${seconds}s · ${poseName(state.set, item.anchorIn)} → ${poseName(state.set, item.anchorOut)}`
    : item.state === 'missing' ? 'missing: the clip file is gone'
      : `set aside: matched at ${item.anchorMatch == null ? 'unscored' : Number(item.anchorMatch).toFixed(2)}`
  const peak = item.state === 'ready' ? mediaUrl(item.file) : ''
  return jsxs('g', { 'data-testid': `avatar-moves-card-${item.id}`, 'data-pose': card.anchorId, 'data-kind': item.kind,
    'data-state': item.state, 'data-next': next ? '1' : '0', role: 'button', tabIndex: 0,
    'aria-label': `${item.name}, ${seconds} seconds, ${poseName(state.set, item.anchorIn)} to ${poseName(state.set, item.anchorOut)}`,
    onClick: () => (item.state === 'ready' ? actions.moves.add(item.id) : actions.moves.inspect(item.id)), children: [
    jsx('rect', { x: card.x, y: card.y, width: card.w, height: card.h, rx: 6, fill: 'var(--ui-surface-2)',
      stroke: next ? 'var(--ui-green)' : 'var(--ui-stroke-tertiary)', 'stroke-width': next ? 1.5 : 1,
      'stroke-dasharray': item.state === 'ready' ? undefined : '3 3' }),
    jsx(FramePicture, { src: peak, at: peakSeconds(item), width: 36, height: 52,
      box: { x: card.x + 6, y: card.y + 3 }, testid: `avatar-moves-peak-${item.id}`,
      label: `${item.name} peak, half way through`, placeholder: item.state === 'missing' ? 'gone' : 'aside' }),
    jsx('text', { x: card.x + 52, y: card.y + 22, fill: 'var(--ui-text-secondary)', 'font-size': 11, children: item.name }),
    jsx('text', { x: card.x + 52, y: card.y + 36, fill: 'var(--ui-text-tertiary)', 'font-size': 10, children: line }),
    item.loop ? jsx('text', { 'data-testid': `avatar-moves-loop-${item.id}`, x: card.x + card.w - 8, y: card.y + card.h - 6,
      'text-anchor': 'end', fill: 'var(--ui-text-tertiary)', 'font-size': 9.5,
      children: `↺ back to ${poseName(state.set, item.anchorOut)}` }) : null
  ] })
}

function MovesLegend() {
  const chip = (key, text, style) => jsx('span', {
    className: 'rounded-full border px-2 py-0.5 text-[0.65rem] text-(--ui-text-tertiary)',
    style: style || { borderColor: 'var(--ui-stroke-tertiary)' }, children: text }, key)
  return jsxs('div', { 'data-testid': 'avatar-moves-legend', className: 'flex flex-wrap gap-1.5', children: [
    chip('order', 'Rest clips → Reactions → Moves → Walks'),
    chip('ring', 'green ring = can come next', { borderColor: 'var(--ui-green)' }),
    chip('pose', 'gold box = a pose', { borderColor: 'var(--ui-accent)' }),
    chip('loop', '↺ = ends on the pose it began on'),
    chip('dashed', 'dashed card = set aside or missing')
  ] })
}

function RouteEditor({ state, actions }) {
  const chips = routeChips(state.set, state.route)
  const saved = Object.keys(state.routes || {})
  return jsxs('div', { 'data-testid': 'avatar-moves-editor',
    className: 'flex flex-wrap gap-3 border-t border-(--ui-stroke-tertiary) pt-2', children: [
    jsxs('div', { className: 'min-w-64 flex-1', children: [
      jsx('h5', { className: 'mb-1 text-(--ui-text-secondary)', children: 'Route being built' }),
      jsxs('div', { 'data-testid': 'avatar-moves-route', 'data-count': chips.length,
        className: 'flex min-h-6 flex-wrap gap-1', children: [
        chips.length
          ? chips.map((chip, index) => jsx('span', {
            'data-testid': `avatar-moves-chip-${index}`, 'data-loop': chip.loop ? '1' : '0', title: chip.name,
            className: 'inline-flex items-center gap-1 rounded-full border border-(--ui-stroke-tertiary) px-2 py-0.5 text-[0.7rem]',
            children: `${index + 1}. ${chip.name}${chip.loop ? ' ↺' : ''}` }, `${chip.id}-${index}`))
          : jsx('span', { 'data-testid': 'avatar-moves-route-empty', className: 'text-[0.7rem] text-(--ui-text-tertiary)',
            children: 'Tap a clip to start the route.' })
      ] }),
      jsx('div', { 'data-testid': 'avatar-moves-rule', className: 'mt-1 text-[0.7rem] text-(--ui-text-tertiary)',
        children: `Next clip must start where the last one ended: ${poseName(state.set, endPose(state.set, state.route))}.` }),
      state.message ? jsx('div', { 'data-testid': 'avatar-moves-message', role: 'alert',
        className: 'mt-1 text-[0.7rem]', style: { color: 'var(--ui-yellow)' }, children: state.message }) : null,
      state.note ? jsx('div', { 'data-testid': 'avatar-moves-note',
        className: 'mt-1 text-[0.7rem] text-(--ui-green)', children: state.note }) : null,
      jsxs('div', { className: 'mt-1.5 flex flex-wrap items-center gap-1.5', children: [
        jsx(Input, { 'data-testid': 'avatar-moves-name', value: state.name, placeholder: 'Name this route to save it',
          spellCheck: false, onChange: event => actions.moves.name(event.target.value) }),
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-moves-undo', onClick: actions.moves.undo,
          children: 'Undo' }),
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-moves-clear', onClick: actions.moves.clear,
          children: 'Clear' }),
        jsx(Button, { size: 'sm', variant: 'secondary', 'data-testid': 'avatar-moves-save', disabled: state.saving,
          onClick: actions.moves.save, children: 'Save' }),
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-moves-play', onClick: actions.moves.play,
          children: 'Play on the call' })
      ] })
    ] }),
    jsxs('div', { className: 'min-w-52', children: [
      jsx('h5', { className: 'mb-1 text-(--ui-text-secondary)', children: 'Saved routes' }),
      saved.length
        ? saved.map(name => jsx('button', { type: 'button', 'data-testid': `avatar-moves-saved-${name}`,
          className: 'block w-full truncate text-left font-mono text-[0.7rem] underline',
          onClick: () => actions.moves.openSaved(name),
          children: `${name} · ${(state.routes[name] || []).length} clips` }, name))
        : jsx('span', { 'data-testid': 'avatar-moves-saved-none', className: 'text-[0.7rem] text-(--ui-text-tertiary)',
          children: 'No route is saved beside this set yet.' }),
      jsx('p', { className: 'mt-1 text-[0.65rem] text-(--ui-text-tertiary)', children: MOVES_SAVED_NOTE })
    ] })
  ] })
}

// AC 42: the sidebar row this page is reached by, the shape the kanban plugin uses (ROUTES_AREA page + this row).
export const MOVES_SIDEBAR = { id: 'moves', area: SIDEBAR_NAV_AREA, order: 40,
  data: { path: '/moves', label: 'Her moves', codicon: 'device-camera-video' } }

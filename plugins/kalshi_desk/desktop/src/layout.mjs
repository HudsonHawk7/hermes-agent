// Which widgets are on the canvas, in what order, which one is expanded, and the size of each one resized
// (`sizes`, kept only for widgets that left their default). Saved through the host's plugin
// storage (window.localStorage under hermes.plugin.kalshi_desk.<LAYOUT_KEY>). A saved layout from another version,
// or one naming a widget this build does not have, is cleaned or replaced by the default, never trusted blindly.

export const LAYOUT_VERSION = 1
export const LAYOUT_KEY = `layout.v${LAYOUT_VERSION}`

function canvasIds(widgets) {
  return widgets.filter(widget => !widget.dock).map(widget => widget.id)
}

// The default canvas before layouts recorded `known`: a layout saved then had seen exactly these and its own widgets.
export const FIRST_DEFAULTS = Object.freeze(['market', 'orderbook', 'review', 'paperbook'])

// `known` is every canvas widget id the layout has seen. A default-on widget it has not seen is new in this build:
// it is added once at the end. One it has seen and is not in `order` was closed, and stays closed.
export function defaultLayout(widgets) {
  return { v: LAYOUT_VERSION, order: widgets.filter(widget => widget.defaultOn && !widget.dock).map(widget => widget.id), expanded: null, known: canvasIds(widgets) }
}

// Widget ids a saved layout may still hold, and the widget each one became, in `order`, `known`, `expanded` and
// `sizes` alike. A layout saved with the Paper book predates the Portfolio and the Positions and watchlist rail: the
// rail joins it just before the Portfolio, unless the layout already knew the rail.
export const RENAMED_WIDGETS = { paperbook: 'portfolio' }
const JOINS_RENAMED = { paperbook: 'watchlist' }

function renamed(id) {
  return RENAMED_WIDGETS[id] || id
}

export function cleanLayout(saved, widgets) {
  if (!saved || typeof saved !== 'object' || saved.v !== LAYOUT_VERSION || !Array.isArray(saved.order)) return null
  const ids = new Set(canvasIds(widgets))
  const recorded = Array.isArray(saved.known) ? saved.known.filter(id => typeof id === 'string').map(renamed) : null
  const order = []
  for (const old of saved.order) {
    const id = renamed(old)
    const joins = JOINS_RENAMED[old]
    const hadJoin = recorded ? recorded.includes(joins) : saved.order.includes(joins)
    if (joins && ids.has(joins) && !order.includes(joins) && !hadJoin) order.push(joins)
    if (ids.has(id) && !order.includes(id)) order.push(id)
  }
  const seen = recorded || [...order, ...FIRST_DEFAULTS.map(renamed)]
  const known = [...new Set(seen)]
  for (const widget of widgets) {
    if (widget.dock || known.includes(widget.id)) continue
    known.push(widget.id)
    if (widget.defaultOn && !order.includes(widget.id)) order.push(widget.id)
  }
  const expanded = renamed(saved.expanded)
  const layout = { v: LAYOUT_VERSION, order, expanded: order.includes(expanded) ? expanded : null, known }
  const sizes = cleanSizes(saved.sizes && typeof saved.sizes === 'object' && !Array.isArray(saved.sizes)
    ? Object.fromEntries(Object.entries(saved.sizes).map(([id, size]) => [renamed(id), size]))
    : saved.sizes, widgets)
  return sizes ? { ...layout, sizes } : layout
}

// ---- size -------------------------------------------------------------------------------------------------------
// A canvas widget's size is `w` grid columns (of 12) by `h` rows of ROW_PX; `h` null means as tall as its content.
// Sizes live in `layout.sizes` only for widgets that were resized, so Reset layout (the default) clears them all.

export const GRID_COLUMNS = 12
export const ROW_PX = 120
export const ROW_GAP_PX = 8
export const MIN_ROWS = 1
export const MAX_ROWS = 10

function spanLimits(widget) {
  return { min: widget.minSpan ?? 1, max: widget.maxSpan ?? GRID_COLUMNS }
}

function clampTo(value, min, max) {
  return Math.min(max, Math.max(min, value))
}

// The size the widget is drawn at: its saved size, else its declared span and its content's height.
export function sizeOf(layout, widget) {
  const saved = layout && layout.sizes ? layout.sizes[widget.id] : null
  const { min, max } = spanLimits(widget)
  return {
    w: clampTo(saved && Number.isInteger(saved.w) ? saved.w : widget.span, min, max),
    h: saved && Number.isInteger(saved.h) ? clampTo(saved.h, MIN_ROWS, MAX_ROWS) : null,
  }
}

// The pixel height of `h` rows, gaps included.
export function rowsHeight(h) {
  return h * ROW_PX + (h - 1) * ROW_GAP_PX
}

// A new size, clamped to the widget's span limits and the rows the grid allows. A size equal to the default is kept
// out of `sizes`, so a widget resized back to where it started is a default widget again.
export function resizeWidget(layout, widget, size) {
  const { min, max } = spanLimits(widget)
  const w = clampTo(Math.round(Number(size.w)), min, max)
  const h = size.h == null ? null : clampTo(Math.round(Number(size.h)), MIN_ROWS, MAX_ROWS)
  const sizes = { ...(layout.sizes || {}) }
  if (w === clampTo(widget.span, min, max) && h == null) delete sizes[widget.id]
  else sizes[widget.id] = { w, h }
  const { sizes: _old, ...rest } = layout
  return Object.keys(sizes).length ? { ...rest, sizes } : rest
}

// Keyboard: left/right one column narrower/wider, up/down one row shorter/taller. A widget as tall as its content
// starts from the rows it fills now (`fromRows`, measured by the canvas).
export function stepSize(layout, widget, key, fromRows = MIN_ROWS) {
  const now = sizeOf(layout, widget)
  const rows = now.h ?? clampTo(fromRows, MIN_ROWS, MAX_ROWS)
  if (key === 'ArrowLeft') return resizeWidget(layout, widget, { w: now.w - 1, h: now.h })
  if (key === 'ArrowRight') return resizeWidget(layout, widget, { w: now.w + 1, h: now.h })
  if (key === 'ArrowUp') return resizeWidget(layout, widget, { w: now.w, h: rows - 1 })
  if (key === 'ArrowDown') return resizeWidget(layout, widget, { w: now.w, h: rows + 1 })
  return layout
}

// The rows a pixel height fills, at least MIN_ROWS.
export function rowsFor(px) {
  return Math.max(MIN_ROWS, Math.round((Number(px) + ROW_GAP_PX) / (ROW_PX + ROW_GAP_PX)))
}

// "Market is now 6 wide, 3 tall": what a resize says in the live region.
export function sizeWords(title, size) {
  return `${title} is now ${size.w} wide, ${size.h == null ? 'as tall as its content' : `${size.h} tall`}`
}

function cleanSizes(saved, widgets) {
  if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return null
  const out = {}
  for (const widget of widgets.filter(item => !item.dock)) {
    const size = saved[widget.id]
    if (!size || typeof size !== 'object' || !Number.isInteger(size.w)) continue
    if (size.h != null && !Number.isInteger(size.h)) continue
    const kept = resizeWidget({ v: LAYOUT_VERSION, order: [] }, widget, size)
    if (kept.sizes) out[widget.id] = kept.sizes[widget.id]
  }
  return Object.keys(out).length ? out : null
}

// A storage that throws on read (a corrupt value, storage switched off) opens the default layout.
export function readLayout(storage, widgets) {
  if (!storage) return defaultLayout(widgets)
  let saved = null
  try {
    saved = storage.get(LAYOUT_KEY, null)
  } catch {
    return defaultLayout(widgets)
  }
  return cleanLayout(saved, widgets) || defaultLayout(widgets)
}

// True when the layout was written; false when there is no storage or it refused the write.
export function writeLayout(storage, layout) {
  if (!storage) return false
  try {
    storage.set(LAYOUT_KEY, layout)
    return true
  } catch {
    return false
  }
}

// Drag: the dragged widget takes the target's place, and the target steps toward where the dragged one came from.
export function moveWidget(layout, id, targetId) {
  const order = layout.order.slice()
  const from = order.indexOf(id)
  const to = order.indexOf(targetId)
  if (from < 0 || to < 0 || from === to) return layout
  order.splice(from, 1)
  order.splice(to, 0, id)
  return { ...layout, order }
}

// Keyboard: one place earlier (-1) or later (+1).
export function nudgeWidget(layout, id, delta) {
  const order = layout.order.slice()
  const from = order.indexOf(id)
  const to = from + delta
  if (from < 0 || to < 0 || to >= order.length) return layout
  order.splice(from, 1)
  order.splice(to, 0, id)
  return { ...layout, order }
}

export function closeWidget(layout, id) {
  return { ...layout, order: layout.order.filter(item => item !== id), expanded: layout.expanded === id ? null : layout.expanded }
}

export function addWidget(layout, id) {
  if (layout.order.includes(id)) return layout
  return { ...layout, order: [...layout.order, id] }
}

export function toggleExpand(layout, id) {
  return { ...layout, expanded: layout.expanded === id ? null : id }
}

// The registered widgets split three ways: on the canvas in layout order, docked right (always shown), and closed.
export function arrange(widgets, layout) {
  const byId = new Map(widgets.map(widget => [widget.id, widget]))
  const canvas = layout.order.map(id => byId.get(id)).filter(widget => widget && !widget.dock)
  return {
    canvas,
    dock: widgets.filter(widget => widget.dock === 'right'),
    closed: widgets.filter(widget => !widget.dock && !layout.order.includes(widget.id)),
  }
}

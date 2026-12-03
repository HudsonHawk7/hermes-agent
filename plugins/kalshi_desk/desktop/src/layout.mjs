// Which widgets are on the canvas, in what order, and which one is expanded. Saved through the host's plugin
// storage (window.localStorage under hermes.plugin.kalshi_desk.<LAYOUT_KEY>). A saved layout from another version,
// or one naming a widget this build does not have, is cleaned or replaced by the default, never trusted blindly.

export const LAYOUT_VERSION = 1
export const LAYOUT_KEY = `layout.v${LAYOUT_VERSION}`

function canvasIds(widgets) {
  return widgets.filter(widget => !widget.dock).map(widget => widget.id)
}

export function defaultLayout(widgets) {
  return { v: LAYOUT_VERSION, order: widgets.filter(widget => widget.defaultOn && !widget.dock).map(widget => widget.id), expanded: null }
}

export function cleanLayout(saved, widgets) {
  if (!saved || typeof saved !== 'object' || saved.v !== LAYOUT_VERSION || !Array.isArray(saved.order)) return null
  const known = new Set(canvasIds(widgets))
  const order = []
  for (const id of saved.order) {
    if (known.has(id) && !order.includes(id)) order.push(id)
  }
  return { v: LAYOUT_VERSION, order, expanded: order.includes(saved.expanded) ? saved.expanded : null }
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

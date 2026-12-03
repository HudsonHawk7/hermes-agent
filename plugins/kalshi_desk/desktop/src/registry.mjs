// The desk's widgets. Each file in widgets/ calls registerWidget once when it loads; the canvas draws them in the
// order they registered. React-free, so the contract is testable without a DOM.

export function createRegistry() {
  const widgets = []
  function register(widget) {
    const { id, title, defaultOn, span, dock, render, note } = widget || {}
    if (typeof id !== 'string' || !/^[a-z][a-z0-9_-]*$/.test(id)) throw new Error(`widget id must be a lowercase word, got ${JSON.stringify(id)}`)
    if (widgets.some(item => item.id === id)) throw new Error(`widget ${id} is registered twice`)
    if (typeof title !== 'string' || !title.trim()) throw new Error(`widget ${id} has no title`)
    if (typeof render !== 'function') throw new Error(`widget ${id} has no render component`)
    if (dock != null && dock !== 'right') throw new Error(`widget ${id}: dock is 'right' or null, got ${JSON.stringify(dock)}`)
    if (note != null && typeof note !== 'function') throw new Error(`widget ${id}: note is a function of the state, or null`)
    const columns = Number(span)
    if (!Number.isInteger(columns) || columns < 1 || columns > 12) throw new Error(`widget ${id}: span is 1 to 12 columns, got ${JSON.stringify(span)}`)
    const entry = Object.freeze({ id, title: title.trim(), defaultOn: defaultOn === true, span: columns, dock: dock || null, render, note: note || null })
    widgets.push(entry)
    return entry
  }
  return {
    register,
    list: () => widgets.slice(),
    byId: id => widgets.find(item => item.id === id) || null,
  }
}

const DESK_WIDGETS = createRegistry()

export function registerWidget(widget) {
  return DESK_WIDGETS.register(widget)
}

export function widgetList() {
  return DESK_WIDGETS.list()
}

// The route strip under her picture: the chips in play order, and the pills that name what went wrong.

export const INFO_PILL_MS = 6000

export function stripItems({ playing, queue, next, names, seams = false }) {
  const ids = [playing, ...queue]
  if (!queue.length && next) {
    ids.push(next)
  }
  const items = []
  ids.filter(Boolean).forEach((id, index) => {
    if (index > 0 && seams) {
      items.push({ kind: 'seam', text: 'same pose' })
    }
    items.push({ kind: 'clip', id, name: names[id] ?? id, now: index === 0 })
  })
  return items
}

// The names the strip shows, looked up one by one so a clip from a set loaded earlier this call (the bridge after
// a switch) keeps its name instead of showing its id.
export function stripNames({ playing, queue, next }, lookup) {
  const ids = [playing, ...(queue || []), next].filter(Boolean)
  return Object.fromEntries(ids.map(id => [id, lookup(id)]))
}

export function createPills() {
  const pills = []
  let nextId = 1
  return {
    list() {
      return pills.map(pill => ({ ...pill }))
    },
    // an error stays until opened or dismissed; information fades after INFO_PILL_MS. The same words twice (a set
    // loaded again on the same call) refresh the pill that is already up instead of showing it beside itself.
    add(kind, text, detail, nowMs) {
      const same = pills.find(item => item.kind === kind && item.text === text)
      if (same) {
        same.detail = detail
        same.at = nowMs
        return same.id
      }
      const pill = { id: nextId++, kind, text, detail, at: nowMs, read: kind !== 'error' }
      pills.unshift(pill)
      return pill.id
    },
    expire(nowMs) {
      for (let index = pills.length - 1; index >= 0; index--) {
        if (pills[index].kind !== 'error' && nowMs - pills[index].at > INFO_PILL_MS) {
          pills.splice(index, 1)
        }
      }
    },
    open(id) {
      const pill = pills.find(item => item.id === id)
      if (pill) {
        pill.read = true
      }
      return pill?.detail ?? null
    },
    dismiss(id) {
      const index = pills.findIndex(item => item.id === id)
      if (index >= 0) {
        pills.splice(index, 1)
      }
    },
    unreadErrors() {
      return pills.filter(pill => pill.kind === 'error' && !pill.read).length
    }
  }
}

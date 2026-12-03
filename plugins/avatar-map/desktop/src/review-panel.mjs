// Bulk review of the open set's pending clips. The pane calls the existing
// /segments/approve and /segments/reject routes once per selected clip, in the
// set's own order. Nothing here writes a manifest. A failed clip stays selected.

export function outfitOf(segment) {
  const tags = segment && segment.tags
  const outfit = tags && typeof tags === 'object' ? tags.outfit : null
  if (Array.isArray(outfit)) {
    return outfit.filter(item => typeof item === 'string' && item.trim()).join(', ')
  }
  if (typeof outfit === 'string' && outfit.trim()) {
    return outfit.trim()
  }
  return ''
}

export function pendingRows(set) {
  if (!set || !Array.isArray(set.segments)) {
    return []
  }
  return set.segments.filter(segment => segment && segment.state === 'pending' && typeof segment.id === 'string' && segment.id).map(segment => {
    const tags = segment.tags && typeof segment.tags === 'object' ? segment.tags : {}
    const spoken = typeof tags.words === 'string' ? tags.words.trim() : ''
    const name = typeof segment.name === 'string' && segment.name.trim() ? segment.name.trim() : segment.id
    return {
      id: segment.id,
      kind: typeof segment.kind === 'string' ? segment.kind : '',
      outfit: outfitOf(segment),
      file: typeof segment.file === 'string' ? segment.file : '',
      name,
      // The approve route refuses empty words. Keep his words when the clip has them; otherwise the clip's own name.
      words: spoken || name,
    }
  })
}

export function selectNone() {
  return []
}

export function selectAll(rows) {
  return rows.map(row => row.id)
}

export function toggle(selected, id) {
  const next = new Set(selected)
  if (next.has(id)) {
    next.delete(id)
  } else {
    next.add(id)
  }
  return [...next]
}

export function progressLine(done, total, verb) {
  const word = verb === 'reject' ? 'rejected' : 'approved'
  return `${done} of ${total} ${word}`
}

export async function runSelected({ rows, selected, verb, post, onStep }) {
  if (verb !== 'approve' && verb !== 'reject') {
    throw new Error(`verb must be approve or reject, not ${verb}`)
  }
  const chosen = new Set(selected)
  const order = rows.filter(row => chosen.has(row.id))
  if (order.length === 0) {
    return { selected: [], errors: {}, done: 0, total: 0, verb, steps: [], line: 'Nothing is selected.' }
  }
  const errors = {}
  const kept = []
  const steps = []
  let done = 0
  for (const row of order) {
    try {
      const answer = await post(verb, row)
      if (answer && answer.ok === false) {
        throw new Error(answer.error || 'the route refused')
      }
      done += 1
      const step = { id: row.id, ok: true, done, total: order.length, line: progressLine(done, order.length, verb) }
      steps.push(step)
      if (onStep) {
        onStep(step)
      }
    } catch (error) {
      const message = String(error && error.message || error)
      errors[row.id] = message
      kept.push(row.id)
      const step = { id: row.id, ok: false, error: message, done, total: order.length, line: progressLine(done, order.length, verb) }
      steps.push(step)
      if (onStep) {
        onStep(step)
      }
    }
  }
  return { selected: kept, errors, done, total: order.length, verb, steps, line: progressLine(done, order.length, verb) }
}

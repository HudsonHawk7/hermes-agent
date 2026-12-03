// The Settings page's logic without the page: how a value reads, what the three-state control means, how a typed
// text becomes the value the plugin router checks, and what the Details panel lists.

export const TRI = [
  { id: 'unset', label: 'Not set (off)' },
  { id: 'on', label: 'On' },
  { id: 'off', label: 'Off' }
]

export function triFromValue(value) {
  return value === true ? 'on' : value === false ? 'off' : 'unset'
}

export function valueFromTri(id) {
  return id === 'on' ? true : id === 'off' ? false : null
}

// The text in an input becomes the value sent to the router; an empty text means "not set".
export function valueFromText(kind, text) {
  const trimmed = String(text ?? '').trim()
  if (!trimmed) {
    return null
  }
  if (kind === 'number') {
    return /^\d+$/.test(trimmed) ? Number(trimmed) : trimmed
  }
  if (kind === 'fraction') {
    return /^\d*\.?\d+$/.test(trimmed) ? Number(trimmed) : trimmed
  }
  if (kind === 'size') {
    const match = trimmed.match(/^(\d+)\s*[x×,\s]\s*(\d+)$/i)
    return match ? [Number(match[1]), Number(match[2])] : trimmed
  }
  return trimmed
}

export function textFromValue(kind, value) {
  if (value === null || value === undefined) {
    return ''
  }
  if (kind === 'size' && Array.isArray(value)) {
    return `${value[0]} × ${value[1]}`
  }
  return String(value)
}

export function notSetLine(row) {
  return row.set ? null : 'Not set — off'
}

// The receipt after Save, in proper words: what was written or unset, for which profile; nothing is "0 setting(s)".
export function savedLine(answer, profile) {
  const changed = (answer.written || []).length + (answer.unset || []).length
  if (!changed) {
    return `Nothing to save for ${profile}`
  }
  return `Saved ${changed} setting${changed === 1 ? '' : 's'} for ${profile}`
}

// Her sets: how many clips are ready and whether the loop will visibly repeat.
export function setHealth(library) {
  const sets = library.sceneSets || []
  const segments = library.segments || []
  return sets.map(set => {
    const mine = segments.filter(segment => segment.sceneSet === set.id)
    const rests = mine.filter(segment => segment.kind === 'base').length
    if (!mine.length) {
      return { id: set.id, name: set.name, text: '0 clips — Make this set', tone: 'warn' }
    }
    const clips = `${mine.length} clip${mine.length === 1 ? '' : 's'} ready`
    if (rests === 0) {
      return { id: set.id, name: set.name, text: `${clips} · no rest clip: she cannot rest here — make one`, tone: 'warn' }
    }
    if (rests === 1) {
      return { id: set.id, name: set.name, text: `${clips} · 1 rest clip: she will visibly repeat — make more`, tone: 'warn' }
    }
    return { id: set.id, name: set.name, text: `${clips} · ${rests} rest clips, so the loop does not visibly repeat`, tone: 'ok' }
  }).concat(Object.entries(library.problems || {}).map(([id, why]) => ({ id, name: id, text: `could not be read: ${why}`, tone: 'error' })))
}

// The Details panel: ids and facts for when something is wrong, never on the call itself. Every value is read,
// never assumed: the rate the element reports, whether the next clip's element really has it loaded, the
// manifest's audio for the clip that is playing.
export function detailsRows(state, folderSet, { playingAudio = null, nextLoaded = null, playbackRate = null } = {}) {
  return [
    { id: 'playing', label: 'Playing', value: state.playing || '—' },
    { id: 'next', label: 'Next (already loaded)', value: state.next ? `${state.next} · ${nextLoaded === state.next ? 'loaded' : 'not loaded yet'}` : '—' },
    { id: 'queue', label: 'Queue', value: `${state.queue.length} queued`, opens: state.queue.length ? state.queue.join(' → ') : 'Nothing queued: resting loop, no repeat' },
    { id: 'voice', label: 'Her voice', value: state.voice },
    { id: 'speed', label: 'Speed', value: typeof playbackRate === 'number' ? `${playbackRate.toFixed(1)}x, pinned at 1.0x` : 'no clip element yet (pinned at 1.0x)' },
    { id: 'sound', label: 'Clip sound', value: playingAudio === 'sfx' ? 'sfx (this clip only)' : 'muted' },
    { id: 'folder', label: 'Clips folder', value: folderSet ? 'avatar_map.library_dir · set' : 'avatar_map.library_dir · not set', opens: 'settings' },
    { id: 'error', label: 'Last error', value: state.lastError || 'none' },
    { id: 'seams', label: 'Show seams', value: state.seams ? 'on' : 'off', toggles: 'seams', note: 'resets when the call ends' }
  ]
}

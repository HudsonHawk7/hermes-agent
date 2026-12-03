// Looks (skins) on the call: Anime is the first library, never a default value.
// The dropdown never writes a look; the picker is the only writer. No pick → "Pick a look".
export const PICK_A_LOOK = 'Pick a look'
export const NO_CLIPS_YET = 'no clips yet: make a still pack in this look'
export const LOOK_NAMES = { anime: 'Anime', call: 'Realistic' }

export function lookName(id) {
  if (!id) return PICK_A_LOOK
  return LOOK_NAMES[id] || String(id)
}

export function selectedLook(stored) {
  return typeof stored === 'string' && stored ? stored : null
}

export function canPick(row) {
  return Boolean(row && row.id && row.ready)
}

export function optionLabel(row) {
  if (!row) return PICK_A_LOOK
  return row.ready ? row.name : `${row.name} — ${row.reason || NO_CLIPS_YET}`
}

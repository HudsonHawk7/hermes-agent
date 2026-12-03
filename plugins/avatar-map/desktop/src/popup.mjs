// The save choice over a new clip. Pure state: the call screen wires this after the GM signs the mockup.
// The clip plays twice, then three buttons. There is no text field.

export const PLAYS = 2

export function saveLabel(words) {
  const phrase = _words(words)
  return `Save as "${phrase}"`
}

export function openPopup(words, recipe) {
  const phrase = _words(words)
  if (typeof recipe !== 'string' || !recipe.trim()) {
    throw new Error('recipe must be the exact recipe line')
  }
  return { words: phrase, recipe: recipe.trim(), playsLeft: PLAYS, phase: 'playing', recipeOpen: false }
}

export function notePlay(popup) {
  if (!popup || popup.phase === 'idle') {
    throw new Error('no clip is waiting')
  }
  if (popup.phase !== 'playing') {
    return popup
  }
  const playsLeft = popup.playsLeft - 1
  if (playsLeft > 0) {
    return { ...popup, playsLeft }
  }
  return { ...popup, playsLeft: 0, phase: 'choosing' }
}

export function toggleRecipe(popup) {
  if (!popup || popup.phase !== 'choosing') {
    throw new Error('the recipe toggle is only on the choice')
  }
  return { ...popup, recipeOpen: !popup.recipeOpen }
}

export function buttons(popup) {
  if (!popup || popup.phase !== 'choosing') {
    return []
  }
  return [
    { key: 'save', label: saveLabel(popup.words), action: 'approve', words: popup.words },
    { key: 'another', label: 'Make another', action: 'queue' },
    { key: 'discard', label: 'Discard', action: 'reject' },
  ]
}

export function choose(popup, key) {
  const button = buttons(popup).find(item => item.key === key)
  if (!button) {
    throw new Error('that is not one of the three buttons')
  }
  return button
}

// A delivered make_move clip, and only that, may open the sheet. A pending clip from the job with no
// source, or a clip with no recipe, does not get a made-up sheet.
export function nextOffer(state, segments) {
  if (!state || state.open !== true || state.savePopup) {
    return null
  }
  const seen = state.seenMoves || {}
  const clip = (Array.isArray(segments) ? segments : []).find(item =>
    item && item.state === 'pending' && item.file
    && item.tags && item.tags.source === 'make_move'
    && !seen[item.id])
  if (!clip) {
    return null
  }
  const tagged = typeof clip.tags.words === 'string' ? clip.tags.words.trim() : ''
  const named = typeof clip.name === 'string' ? clip.name.trim() : ''
  const words = tagged || named
  const recipe = typeof clip.recipe === 'string' ? clip.recipe.trim() : ''
  if (!words || !recipe) {
    return { error: `${clip.id}: a delivered move needs his words and the exact recipe`, seenId: clip.id }
  }
  const sceneSet = state.set && state.set.sceneSet
  if (typeof sceneSet !== 'string' || !sceneSet) {
    return { error: `${clip.id}: the call has no set to save into`, seenId: clip.id }
  }
  return {
    popup: { ...openPopup(words, recipe), segment: clip.id, sceneSet, file: clip.file, audio: clip.audio },
    seenId: clip.id,
  }
}

function _words(words) {
  if (typeof words !== 'string' || !words.trim()) {
    throw new Error('words must be what he said')
  }
  return words.trim()
}

// Every sentence the call screen shows, in one place. CALL_LABEL is the one constant the GM may rename (Q6).
export const CALL_LABEL = 'Call with {girl}'
export const PLUGIN_ID = 'avatar-map'
export const SETTING_FOLDER = 'avatar_map.library_dir'
export const SETTING_SELF_VIEW = 'avatar_map.self_view'
export const SETTING_LIVE_LIPSYNC = 'avatar_map.live_lipsync'
export const SETTING_PRIVATE = 'avatar_map.private_sets'
export const SETTING_ANCHOR_MATCH = 'avatar_map.anchor_match_min'
export const OFF_LINE = `Avatar map: off — set ${SETTING_FOLDER}`
// Hermes Desktop's microphone is the composer's own (use-mic-recorder.ts / use-voice-conversation.ts); no SDK door
// reads or flips it, so the call shows where it lives instead of a button that would only pretend.
export const MIC_NOTE = 'Mic: the composer’s mic button'
export const CAMERA_OFF = 'Camera off · only ever on this screen · Split and Small me need it'
export const PRIVACY = 'Only on this screen. Never sent to her, never recorded.'
export const RESTING_LOOP = 'resting loop'
export const ON_THE_CALL = 'on the call'

// The off line: the folder when it is not set; any other reason as the plugin's door gave it.
export function offLine(error) {
  if (!error || /is not set/.test(error)) {
    return OFF_LINE
  }
  return `Avatar map: off — ${error}`
}

export function callLabel(girl) {
  return CALL_LABEL.replace('{girl}', girl || 'her')
}

export function clock(ms) {
  const total = Math.max(0, Math.floor(ms / 1000))
  const minutes = Math.floor(total / 60)
  const seconds = String(total % 60).padStart(2, '0')
  return `${minutes}:${seconds}`
}

export function seconds(ms) {
  return `${(ms / 1000).toFixed(1)} s`
}

export function endedLine(durationMs) {
  const total = Math.floor(durationMs / 1000)
  const minutes = Math.floor(total / 60)
  return `Call ended · ${minutes} min ${total % 60} s · she is back on her resting loop in the tile`
}

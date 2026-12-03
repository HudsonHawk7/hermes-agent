// What may be streamed through hermes-media:// and how a clip element is set up. Hermes streams audio and video
// only (apps/desktop/electron/media-protocol.ts:4-16; anything else is answered 415 at :130-132), so a pose
// still is never streamed: the blurred fill is a rest clip paused on its first frame, which IS the pose still by
// construction (DESIGN §5.7, §6).

export const STREAMABLE_EXTENSIONS = new Set(['.avi', '.flac', '.m4a', '.mkv', '.mov', '.mp3', '.mp4', '.ogg', '.opus', '.wav', '.webm'])

export function mediaUrl(path) {
  if (typeof path !== 'string' || !path) {
    return null
  }
  const dot = path.lastIndexOf('.')
  const extension = dot >= 0 ? path.slice(dot).toLowerCase() : ''
  if (!STREAMABLE_EXTENSIONS.has(extension)) {
    return null
  }
  return `hermes-media://stream/${encodeURIComponent(path)}`
}

// The first ready rest clip of the set: paused on frame 0 it shows the primary pose still.
export function fillClip(set) {
  if (!set || !Array.isArray(set.segments)) {
    return null
  }
  return set.segments.find(segment => segment.kind === 'base' && segment.state === 'ready' && segment.anchorIn === set.primaryAnchor)
    ?? set.segments.find(segment => segment.kind === 'base' && segment.state === 'ready')
    ?? null
}

// Every clip element: muted unless the manifest says sfx (a voice track never plays), rate pinned at 1 (AC 14).
export function elementSettings(clip) {
  return { muted: !(clip && clip.audio === 'sfx'), playbackRate: 1 }
}

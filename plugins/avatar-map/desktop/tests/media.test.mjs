import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

import { elementSettings, fillClip, mediaUrl, STREAMABLE_EXTENSIONS } from '../src/media.mjs'

const BUNDLE = join(dirname(fileURLToPath(import.meta.url)), '..', 'plugin.js')

test('hermes-media:// streams only what Hermes streams: audio and video, never a still (AC 29)', () => {
  // mirrors apps/desktop/electron/media-protocol.ts:4-16; anything else is answered 415 (:130-132)
  assert.deepEqual([...STREAMABLE_EXTENSIONS].sort(), ['.avi', '.flac', '.m4a', '.mkv', '.mov', '.mp3', '.mp4', '.ogg', '.opus', '.wav', '.webm'])
  assert.equal(mediaUrl('D:\\clips\\call\\kitchen-morning\\base-breathe-01.mp4'), 'hermes-media://stream/D%3A%5Cclips%5Ccall%5Ckitchen-morning%5Cbase-breathe-01.mp4')
  assert.equal(mediaUrl('D:\\clips\\call\\kitchen-morning\\anchors\\A0.png'), null)
  assert.equal(mediaUrl('/x/y/still.JPG'), null)
  assert.equal(mediaUrl(''), null)
  assert.equal(mediaUrl(null), null)
})

test('the bundle never points hermes-media:// at a still', () => {
  const bundle = readFileSync(BUNDLE, 'utf8')
  assert.doesNotMatch(bundle, /mediaUrl\([^)]*still/, 'a pose still must not be streamed')
  assert.doesNotMatch(bundle, /backgroundImage[^\n]*hermes-media/, 'no CSS url() over hermes-media://')
  assert.doesNotMatch(bundle, /hermes-media:\/\/stream\/[^`'"$]*\.(png|jpe?g|webp|gif)/i)
})

test('the blurred fill is a paused rest clip on its first frame, which is the pose still by construction (AC 29)', () => {
  const set = { primaryAnchor: 'A0', segments: [
    { id: 'spark-x', kind: 'spark', anchorIn: 'A0', anchorOut: 'A0', state: 'ready', file: 'x.mp4' },
    { id: 'base-missing', kind: 'base', anchorIn: 'A0', anchorOut: 'A0', state: 'missing', file: 'm.mp4' },
    { id: 'base-breathe-01', kind: 'base', anchorIn: 'A0', anchorOut: 'A0', state: 'ready', file: 'b.mp4' }
  ] }
  assert.deepEqual(fillClip(set), set.segments[2])
  assert.equal(fillClip({ primaryAnchor: 'A0', segments: [] }), null)
  assert.equal(fillClip(null), null)
})

test('every clip element is muted unless the manifest says sfx, and its rate is pinned at 1 (AC 14)', () => {
  assert.deepEqual(elementSettings({ audio: 'muted' }), { muted: true, playbackRate: 1 })
  assert.deepEqual(elementSettings({ audio: 'sfx' }), { muted: false, playbackRate: 1 })
  assert.deepEqual(elementSettings({}), { muted: true, playbackRate: 1 })
  assert.deepEqual(elementSettings({ audio: 'voice' }), { muted: true, playbackRate: 1 }, 'only sfx may sound; a voice track never plays')
})

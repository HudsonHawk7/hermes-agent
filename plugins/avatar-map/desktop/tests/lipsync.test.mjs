import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'

import { amountFromEnvelope, mapCoverBox, mouthBoxFor, paintLipsyncFrame, speakMouth, DEMO_MOUTH, DEMO_SIZE } from '../src/lipsync.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const TEETH = [236, 220, 208]
const TEETH_LINE = [176, 162, 150]
const GUM = [168, 90, 96]
const CAVITY = [70, 42, 52]

test('NULL live_lipsync and barge-in keep the mouth closed (AC 45, AC 46)', () => {
  const envelope = { rms: [0, 0.9, 0], startedAtMs: 1000, fps: 50, durationMs: 40 }
  assert.equal(amountFromEnvelope(envelope, 1020, { liveLipsync: false }), 0)
  assert.equal(amountFromEnvelope(envelope, 1020, { liveLipsync: true, interrupted: true }), 0)
  assert.equal(amountFromEnvelope(null, 1020, { liveLipsync: true }), 0)
})

test('the live RMS door opens the mouth only while live_lipsync is on (AC 44)', () => {
  const envelope = { rms: [0, 0.8, 0], startedAtMs: 1000, fps: 50, durationMs: 40 }
  assert.equal(amountFromEnvelope(envelope, 1000, { liveLipsync: true }), 0)
  assert.equal(amountFromEnvelope(envelope, 1020, { liveLipsync: true }), 0.8)
  assert.equal(amountFromEnvelope(envelope, 1040, { liveLipsync: true }), 0)
  assert.equal(amountFromEnvelope({ rms: 0.5 }, 0, { liveLipsync: true }), 0.5)
})

test('array RMS stays closed when now is a rAF timestamp against an epoch startedAtMs (AC 44)', () => {
  const started = 1_700_000_000_000
  const envelope = { rms: [0.9, 0.9, 0.9], startedAtMs: started, fps: 50, durationMs: 60_000 }
  assert.equal(amountFromEnvelope(envelope, 40, { liveLipsync: true }), 0)
  assert.equal(amountFromEnvelope(envelope, 3_600_000, { liveLipsync: true }), 0)
  assert.equal(amountFromEnvelope(envelope, 3_196_800_000, { liveLipsync: true }), 0)
  assert.equal(amountFromEnvelope(envelope, started + 20, { liveLipsync: true }), 0.9)
})

test('the overlay tick samples playback with Date.now, not the rAF timestamp (AC 44)', () => {
  const src = readFileSync(join(HERE, '../src/plugin.mjs'), 'utf8')
  assert.match(src, /amountFromEnvelope\(playbackEnvelope\(\), Date\.now\(\)/)
  assert.doesNotMatch(src, /amountFromEnvelope\(playbackEnvelope\(\), now,/)
})

test('fixtures without a cached box use the demo mouth, scaled to the clip (AC 44)', () => {
  assert.deepEqual(mouthBoxFor(null, DEMO_SIZE), DEMO_MOUTH)
  assert.deepEqual(mouthBoxFor({ mouthBox: { x: 10, y: 20, w: 30, h: 40 } }), { x: 10, y: 20, w: 30, h: 40 })
  const half = mouthBoxFor({}, [384, 640])
  assert.equal(half.w, DEMO_MOUTH.w / 2)
})

test('cover mapping keeps the mouth on the painted pixels', () => {
  const mapped = mapCoverBox({ x: 0, y: 0, w: 100, h: 100 }, 100, 100, 200, 200)
  assert.deepEqual(mapped, { x: 0, y: 0, w: 200, h: 200 })
})

test('speak() is identity at rest and opens the jaw when amount is live (AC 44)', () => {
  const width = 8
  const height = 8
  const pixels = new Uint8ClampedArray(width * height * 4)
  for (let i = 0; i < pixels.length; i += 4) {
    pixels[i] = 180
    pixels[i + 1] = 90
    pixels[i + 2] = 90
    pixels[i + 3] = 255
  }
  const box = { x: 1, y: 1, w: 6, h: 6 }
  const rest = speakMouth(pixels, width, height, box, 0)
  assert.deepEqual(rest, pixels)
  const open = speakMouth(pixels, width, height, box, 1)
  assert.notDeepEqual(open, pixels)
  assert.equal(open.length, pixels.length)
})

test('paintLipsyncFrame at rest does not paint and does not read the video (AC 44, AC 45)', () => {
  const calls = { drawImage: 0, getImageData: 0, putImageData: 0, clearRect: 0 }
  const canvas = fakeCanvas(40, 40, calls)
  const level = paintLipsyncFrame(canvas, taintedVideo(), { amount: 0, box: { x: 0, y: 0, w: 40, h: 40 } })
  assert.equal(level, 0)
  assert.equal(calls.drawImage, 0)
  assert.equal(calls.getImageData, 0)
  assert.equal(calls.putImageData, 0)
  assert.ok(calls.clearRect > 0)
})

test('paintLipsyncFrame paints teeth without reading the video, even if getImageData would throw (AC 44)', () => {
  const calls = { drawImage: 0, getImageData: 0, putImageData: 0, clearRect: 0 }
  const canvas = fakeCanvas(40, 40, calls)
  const level = paintLipsyncFrame(canvas, taintedVideo(), { amount: 0.92, box: { x: 0, y: 0, w: 40, h: 40 } })
  assert.ok(level > 0.04)
  assert.equal(calls.drawImage, 0)
  assert.equal(calls.getImageData, 0)
  assert.equal(calls.putImageData, 1)
  assert.equal(calls.clearRect, 1)
  const painted = canvas._lastPut
  assert.ok(painted)
  assert.ok(countPalette(painted) > 100)
})

function taintedVideo() {
  return { videoWidth: 40, videoHeight: 40 }
}

function fakeCanvas(width, height, calls) {
  const ctx = {
    clearRect() { calls.clearRect += 1 },
    drawImage() {
      calls.drawImage += 1
      throw new Error("SecurityError: The canvas has been tainted by cross-origin data.")
    },
    getImageData() {
      calls.getImageData += 1
      throw new Error("SecurityError: The canvas has been tainted by cross-origin data.")
    },
    putImageData(img) {
      calls.putImageData += 1
      canvas._lastPut = img && img.data
    },
  }
  const canvas = {
    width,
    height,
    _lastPut: null,
    getContext(kind) { return kind === '2d' || kind == null ? ctx : null },
  }
  return canvas
}

function countPalette(data) {
  let n = 0
  for (let i = 0; i < data.length; i += 4) {
    if (matches(data, i, TEETH) || matches(data, i, TEETH_LINE) || matches(data, i, GUM) || matches(data, i, CAVITY)) {
      n += 1
    }
  }
  return n
}

function matches(data, i, color) {
  return data[i] === color[0] && data[i + 1] === color[1] && data[i + 2] === color[2]
}

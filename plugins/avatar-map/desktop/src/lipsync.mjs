// Canvas port of t_563ae245 speak() / viseme_jaw_teeth: jaw split + teeth in the gap, rest frames identity.
// Driven from host.voice.playback() RMS. Never a second player. Never ffmpeg. Never OpenCV at call time.

export const DEMO_MOUTH = { x: 300, y: 500, w: 180, h: 120 }
export const DEMO_SIZE = [768, 1280]

const TEETH = [236, 220, 208]
const TEETH_LINE = [176, 162, 150]
const GUM = [168, 90, 96]
const CAVITY = [70, 42, 52]

export function amountFromEnvelope(envelope, nowMs, { liveLipsync = false, interrupted = false } = {}) {
  if (liveLipsync !== true) {
    return 0
  }
  if (interrupted) {
    return 0
  }
  if (!envelope) {
    return 0
  }
  const sample = currentRms(envelope, nowMs)
  if (!(sample > 0)) {
    return 0
  }
  return sample > 1 ? 1 : sample
}

function currentRms(envelope, nowMs) {
  const rms = envelope.rms
  if (typeof rms === 'number') {
    return Number.isFinite(rms) ? rms : 0
  }
  if (!Array.isArray(rms) || rms.length === 0) {
    return 0
  }
  if (rms.length === 1) {
    const only = Number(rms[0])
    return Number.isFinite(only) ? only : 0
  }
  const started = Number(envelope.startedAtMs)
  const now = Number(nowMs)
  if (!Number.isFinite(started) || !Number.isFinite(now) || now < started) {
    return 0
  }
  const fps = Number(envelope.fps)
  const rate = Number.isFinite(fps) && fps > 0 ? fps : 50
  const index = Math.floor((now - started) * rate / 1000)
  if (index < 0 || index >= rms.length) {
    return 0
  }
  const sample = Number(rms[index])
  return Number.isFinite(sample) ? sample : 0
}

export function mouthBoxFor(clip, videoSize) {
  const native = clip && clip.mouthBox
  if (native && Number.isFinite(Number(native.x)) && Number.isFinite(Number(native.y))
      && Number(native.w) > 0 && Number(native.h) > 0) {
    return { x: Number(native.x), y: Number(native.y), w: Number(native.w), h: Number(native.h) }
  }
  const srcW = (videoSize && videoSize[0]) || DEMO_SIZE[0]
  const srcH = (videoSize && videoSize[1]) || DEMO_SIZE[1]
  return {
    x: DEMO_MOUTH.x * srcW / DEMO_SIZE[0],
    y: DEMO_MOUTH.y * srcH / DEMO_SIZE[1],
    w: DEMO_MOUTH.w * srcW / DEMO_SIZE[0],
    h: DEMO_MOUTH.h * srcH / DEMO_SIZE[1]
  }
}

export function mapCoverBox(box, srcW, srcH, dstW, dstH, fit = 'cover') {
  if (!box || !(srcW > 0) || !(srcH > 0) || !(dstW > 0) || !(dstH > 0)) {
    return null
  }
  const scale = fit === 'contain'
    ? Math.min(dstW / srcW, dstH / srcH)
    : Math.max(dstW / srcW, dstH / srcH)
  const ox = (dstW - srcW * scale) / 2
  const oy = (dstH - srcH * scale) / 2
  return {
    x: Math.round(box.x * scale + ox),
    y: Math.round(box.y * scale + oy),
    w: Math.round(box.w * scale),
    h: Math.round(box.h * scale)
  }
}

export function speakMouth(data, width, height, box, amount) {
  const out = new Uint8ClampedArray(data)
  if (!(amount > 0.04) || !box) {
    return out
  }
  const x0 = Math.max(0, Math.floor(box.x))
  const y0 = Math.max(0, Math.floor(box.y))
  const bw = Math.min(width - x0, Math.floor(box.w))
  const bh = Math.min(height - y0, Math.floor(box.h))
  if (bw < 4 || bh < 4) {
    return out
  }
  const crop = new Uint8ClampedArray(bw * bh * 4)
  for (let y = 0; y < bh; y++) {
    const src = ((y0 + y) * width + x0) * 4
    crop.set(data.subarray(src, src + bw * 4), y * bw * 4)
  }
  const split = Math.max(2, Math.round(bh * 0.45))
  const open = Math.min(0.62 * bh, Math.max(1, (28 + 58 * amount) * (bh / 120)))
  const up = Math.round(open * 0.55)
  const down = Math.round(open * 0.45)
  const upper = shiftRows(crop, bw, bh, -up)
  const lower = shiftRows(crop, bw, bh, down)
  const spoken = new Uint8ClampedArray(crop.length)
  spoken.set(upper.subarray(0, split * bw * 4), 0)
  spoken.set(lower.subarray(split * bw * 4), split * bw * 4)
  fillCavity(spoken, bw, bh, split, open)
  for (let y = 0; y < bh; y++) {
    const dst = ((y0 + y) * width + x0) * 4
    out.set(spoken.subarray(y * bw * 4, (y + 1) * bw * 4), dst)
  }
  return out
}

function shiftRows(src, width, height, dy) {
  const dst = new Uint8ClampedArray(src.length)
  const stride = width * 4
  for (let y = 0; y < height; y++) {
    let sy = y - dy
    if (sy < 0) sy = 0
    if (sy >= height) sy = height - 1
    dst.set(src.subarray(sy * stride, (sy + 1) * stride), y * stride)
  }
  return dst
}

function fillCavity(rgba, width, height, split, open) {
  const cx = width / 2
  const cy = split
  const rx = Math.max(2, width * 0.42)
  const ry = Math.max(2, open * 0.95)
  const teethTop = split - Math.max(1, Math.round(open * 0.22))
  const teethBot = split + Math.max(1, Math.round(open * 0.28))
  const gumTop = split - Math.max(2, Math.round(open * 0.48))
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const dx = (x - cx) / rx
      const dy = (y - cy) / ry
      if (dx * dx + dy * dy > 1) continue
      const i = (y * width + x) * 4
      let color = CAVITY
      if (y >= gumTop && y < teethTop) color = GUM
      else if (y >= teethTop && y <= teethBot) color = Math.abs(y - split) <= 1 ? TEETH_LINE : TEETH
      rgba[i] = color[0]
      rgba[i + 1] = color[1]
      rgba[i + 2] = color[2]
      rgba[i + 3] = 255
    }
  }
}

export function paintLipsyncFrame(canvas, video, { amount, box, fit = 'cover' } = {}) {
  if (!canvas || typeof canvas.getContext !== 'function') return 0
  const ctx = canvas.getContext('2d')
  if (!ctx) return 0
  const dstW = canvas.width
  const dstH = canvas.height
  if (!(dstW > 0) || !(dstH > 0)) return 0
  ctx.clearRect(0, 0, dstW, dstH)
  const level = amount > 0.04 ? amount : 0
  if (!level || !box) return 0
  const srcW = (video && video.videoWidth) || dstW
  const srcH = (video && video.videoHeight) || dstH
  const mapped = mapCoverBox(box, srcW, srcH, dstW, dstH, fit)
  if (!mapped || mapped.w < 4 || mapped.h < 4) return 0
  // Never sample the playing <video>. hermes-media streams taint a file:// canvas,
  // and a read-then-catch used to wipe the mouth every frame (AC 44). Rest stays
  // identity (clear overlay). Open paints speak() into generated pixels.
  const spoken = speakMouth(
    new Uint8ClampedArray(mapped.w * mapped.h * 4),
    mapped.w,
    mapped.h,
    { x: 0, y: 0, w: mapped.w, h: mapped.h },
    level,
  )
  const img = typeof ImageData === 'function'
    ? new ImageData(spoken, mapped.w, mapped.h)
    : { data: spoken, width: mapped.w, height: mapped.h }
  try {
    ctx.putImageData(img, mapped.x, mapped.y)
  } catch {
    return 0
  }
  return level
}

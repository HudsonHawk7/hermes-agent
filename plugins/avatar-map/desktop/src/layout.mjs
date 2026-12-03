// Her picture follows the set's frame. A landscape set (desk call) fills the stage at its own ratio.
// A portrait set stays the 3:5 box this pane has always used. The layouts and what each needs.

export const LAYOUTS = ['split', 'smallMe', 'justHer', 'full']
export const NEEDS_CAMERA = new Set(['split', 'smallMe'])
export const PIP_WIDTH = 110

export function frameWord(size) {
  if (!Array.isArray(size) || size.length < 2 || !(size[0] > 0) || !(size[1] > 0)) return 'portrait'
  if (size[0] > size[1]) return 'landscape'
  if (size[0] === size[1]) return 'square'
  return 'portrait'
}

export function videoFit(size) {
  return frameWord(size) === 'landscape' ? 'contain' : 'cover'
}

export function fitPortrait(width, height) {
  const safeWidth = Math.max(0, width)
  const safeHeight = Math.max(0, height)
  const fittedHeight = Math.min(safeHeight, (safeWidth * 5) / 3)
  return { width: Math.round((fittedHeight * 3) / 5), height: Math.round(fittedHeight) }
}

// Fit a frame of `size` inside the stage without cropping. Portrait (and anything not landscape)
// keeps the old 3:5 box so a home call looks exactly as before.
export function fitFrame(width, height, size) {
  if (frameWord(size) !== 'landscape') return fitPortrait(width, height)
  const safeWidth = Math.max(0, width)
  const safeHeight = Math.max(0, height)
  const ratio = size[0] / size[1]
  const fittedWidth = Math.min(safeWidth, safeHeight * ratio)
  const fittedHeight = fittedWidth / ratio
  return { width: Math.round(fittedWidth), height: Math.round(fittedHeight) }
}

// Camera off means her alone, big: a layout that needs the camera falls back to justHer.
export function layoutFor(requested, cameraOn) {
  const wanted = LAYOUTS.includes(requested) ? requested : 'justHer'
  return !cameraOn && NEEDS_CAMERA.has(wanted) ? 'justHer' : wanted
}

export function layoutAllowed(layout, cameraOn) {
  return cameraOn || !NEEDS_CAMERA.has(layout)
}

// The boxes on the stage for a layout, given the stage size (gap between the two split boxes is 6 px).
// `size` is the loaded set's [width, height]. Left out, every box stays the portrait 3:5 fit.
export function stageBoxes(layout, stage, cameraOn, size) {
  const mode = layoutFor(layout, cameraOn)
  const inner = { width: Math.max(0, stage.width - 12), height: Math.max(0, stage.height - 12) }
  if (mode === 'split') {
    const her = fitFrame((inner.width - 6) / 2, inner.height, size)
    const me = fitPortrait((inner.width - 6) / 2, inner.height)
    return { mode, her, me }
  }
  const her = fitFrame(inner.width, inner.height, size)
  if (mode === 'smallMe') {
    return { mode, her, me: { width: PIP_WIDTH, height: Math.round((PIP_WIDTH * 5) / 3), pip: true } }
  }
  return { mode, her, me: null }
}

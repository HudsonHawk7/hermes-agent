import { atom } from 'nanostores'

// True for a short moment after a noise-only transcript is dropped (never sent
// as a turn). The listening chip reads it to show "ignored: background noise".
// A repeat drop restarts the timer, so the hint stays up while noise continues.
export const $voiceNoiseHintVisible = atom<boolean>(false)

const HINT_MS = 2_500
let clearTimer: number | null = null

export function showVoiceNoiseHint(): void {
  $voiceNoiseHintVisible.set(true)

  if (clearTimer !== null) {
    window.clearTimeout(clearTimer)
  }

  clearTimer = window.setTimeout(() => {
    clearTimer = null
    $voiceNoiseHintVisible.set(false)
  }, HINT_MS)
}

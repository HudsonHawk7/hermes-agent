import { atom } from 'nanostores'

/**
 * A send can be aimed at a chat that does not exist yet.
 *
 * A roster click on a bot whose Bot Chat has never been minted cannot bind the
 * window to that chat until the chat exists on HER backend — and on a cold
 * backend that is seconds, not milliseconds (12/2: the pane's owner hint was
 * set in 4 ms, her "Bot Chat" row landed in her state.db ~2.8 s later, and the
 * window bound to it after that). A line typed inside the gap used to leave as
 * an ordinary new chat on the AMBIENT backend: the tab said her name, the turn
 * was stored in the previous bot's profile, and nothing said so.
 *
 * So the surface that is preparing a chat claims a hold for the window BEFORE
 * it starts, and releases it once the window is actually bound to the chat it
 * opened (or the open failed). `submitPromptText` waits the hold out and only
 * then reads its destination, which is what makes the destination the chat
 * that was bound instead of the one that happened to be on screen.
 *
 * Two properties matter and are both tested:
 *
 *  - it is reference-counted. A second click while the first open is still in
 *    flight claims its own hold, and the window stays held until the LAST of
 *    them settles — otherwise the first open's release would hand a send back
 *    to a window that is still moving.
 *  - it is visible. A held send must never look like a lost one, so the window
 *    renders `$sendHold` as a pill above the composer (`SendHoldHint`).
 */

export type SendHold = { label: string }

const labels = new Map<number, string>()
let nextHoldId = 1
let waiters: Array<() => void> = []

export const $sendHold = atom<SendHold | null>(null)

function publish() {
  const first = labels.values().next()

  $sendHold.set(first.done ? null : { label: first.value })
}

/**
 * Claim the window's sends until the returned release is called. `label` is
 * shown to the user verbatim ("Opening Companion Fixture's chat…"), so the
 * claimer owns the wording. Releasing twice is a no-op, and every release
 * wakes the waiters once the last claim is gone.
 */
export function holdSends(label: string): () => void {
  const id = nextHoldId++

  labels.set(id, label)
  publish()

  let released = false

  return () => {
    if (released) {
      return
    }

    released = true
    labels.delete(id)
    publish()

    if (labels.size > 0) {
      return
    }

    const pending = waiters

    waiters = []

    for (const wake of pending) {
      wake()
    }
  }
}

/** Whether any surface is currently preparing a send's destination. */
export function sendsHeld(): boolean {
  return labels.size > 0
}

/** The label of the oldest outstanding hold, for messages + the pill. */
export function sendHoldLabel(): string | null {
  return labels.values().next().value ?? null
}

/**
 * Resolve once no hold remains. `timeout` bounds the wait so a claim that is
 * never released (a plugin bug, a wedged open) surfaces as a refused send with
 * the draft intact instead of a composer that silently ignores Enter forever.
 */
export function waitForSendHolds(timeout: number): Promise<'clear' | 'timeout'> {
  if (labels.size === 0) {
    return Promise.resolve('clear')
  }

  return new Promise(resolve => {
    let timer: ReturnType<typeof setTimeout> | undefined

    const wake = () => {
      if (timer !== undefined) {
        clearTimeout(timer)
      }

      resolve('clear')
    }

    waiters.push(wake)

    timer = setTimeout(() => {
      const index = waiters.indexOf(wake)

      if (index >= 0) {
        waiters.splice(index, 1)
      }

      resolve('timeout')
    }, timeout)
  })
}

/** Test seam: drop every hold and waiter without releasing anything. */
export function resetSendHolds(): void {
  labels.clear()
  waiters = []
  $sendHold.set(null)
}

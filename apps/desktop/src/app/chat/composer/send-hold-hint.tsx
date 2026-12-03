import { useStore } from '@nanostores/react'

import { composerFloatingPill } from '@/components/chat/composer-dock'
import { cn } from '@/lib/utils'
import { $sendHold } from '@/store/send-hold'

/**
 * A held send, said out loud.
 *
 * Some surfaces open a chat that has to be minted on its own backend before
 * the window can bind to it — a roster click on a bot whose Bot Chat has never
 * existed is the slow one (she has to be started, then her chat created, then
 * the route lands: seconds, and tens of seconds on a cold backend). A send
 * typed in that gap is held so it goes to the chat the click opened instead of
 * wherever the composer was still pointed (`$sendHold`, `submitPromptText`).
 *
 * A held send that shows nothing is indistinguishable from a lost one, so the
 * pill names what is being opened and says, in the same place the composer
 * already announces its send target, that Enter is waiting for it. It replaces
 * `SendTargetHint` while it is up: that pill's job is to say where a send will
 * go, and during a hold the honest answer is "not yet".
 */
export function SendHoldHint() {
  const hold = useStore($sendHold)

  if (!hold) {
    return null
  }

  return (
    <span
      aria-live="polite"
      className={cn(composerFloatingPill, 'cursor-default hover:bg-(--composer-fill) hover:text-(--ui-text-secondary)')}
      data-slot="composer-send-hold"
      role="status"
    >
      <span aria-hidden="true" className="size-1.5 shrink-0 animate-pulse rounded-full bg-(--ui-accent)" />
      {hold.label}
    </span>
  )
}

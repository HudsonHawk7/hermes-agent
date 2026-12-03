/** Wire types for the Hyperdrive Jump door. Dependency-free: main, preload and the renderer all import it. */

export type JumpSlotName = 'A' | 'B'

export interface JumpSlot {
  checks_ok: boolean
  prepared: boolean
  prepared_at: null | string
  sha: null | string
  subject: null | string
}

export interface JumpUpstream {
  behind_count: number
  sha: string
  subject: string
}

export interface JumpHistoryEntry {
  at: string
  by: string
  from: string
  to: string
}

/** `hermes jump status --json`. */
export interface JumpStatus {
  active: JumpSlotName
  /** An update is running. */
  busy: boolean
  history: JumpHistoryEntry[]
  restart_pending: boolean
  slots: Record<JumpSlotName, JumpSlot>
  /** The current step text while busy. */
  step: null | string
  upstream: JumpUpstream | null
}

export type JumpRequest =
  | { action: 'back' }
  | { action: 'prepare'; to?: string }
  | { action: 'status' }
  | { action: 'switch' }

export type JumpResult =
  /** The CLI exited 2 with a `REFUSED: <reason>` line; the reason is verbatim. */
  | { kind: 'error'; message: string }
  /** Today's layout: no `slots\state.json`, so nothing was spawned. */
  | { kind: 'no-slots' }
  | { kind: 'refused'; reason: string }
  | { kind: 'started' }
  /** `prepare`: the helper this window started (alive, or how it ended). Status itself is the CLI's. */
  | { kind: 'status'; prepare: { failure: null | string; running: boolean }; status: JumpStatus }
  /** The helper is running and Desktop is closing; it relaunches from the new slot. */
  | { kind: 'switching' }

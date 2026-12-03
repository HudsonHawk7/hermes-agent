/** Wire types for the Hyperdrive Jump door. Dependency-free: main, preload and the renderer all import it. */

export type JumpSlotName = 'A' | 'B'

/** A slot that does not exist reads as nulls and false. */
export interface JumpSlot {
  checks_ok: boolean
  /** The sha this slot last ran as the live install; Go back is possible while it still equals `sha`. */
  last_ran_sha: null | string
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

export type JumpHistoryKind = 'adopt' | 'back' | 'switch'

export type JumpHistoryOutcome = 'ok' | 'rollback_failed' | 'rolled_back'

export interface JumpHistoryEntry {
  at: string
  by: string
  from: string
  kind: JumpHistoryKind
  outcome: JumpHistoryOutcome
  to: string
}

/** `hermes jump status --json`, schema 1. */
export interface JumpStatus {
  active: JumpSlotName
  /** An update is running. */
  busy: boolean
  history: JumpHistoryEntry[]
  last_failure: null | string
  restart_pending: boolean
  schema: 1
  slots: Record<JumpSlotName, JumpSlot>
  /** The current step text while busy. */
  step: null | string
  upstream: JumpUpstream | null
}

export type JumpRequest =
  | { action: 'back' }
  /** Is this a slotted install? Cheap: a file check, no CLI run. */
  | { action: 'layout' }
  | { action: 'prepare'; to?: string }
  /** `fetch` asks the CLI to refresh upstream first (`--fetch`); the panel sends it once, on open. */
  | { action: 'status'; fetch?: true }
  | { action: 'switch' }

/** A refusal or failure of the last switch/back this process attempted, held until the panel reads it. */
export interface JumpLastResult {
  kind: 'error' | 'refused'
  message: string
}

export type JumpResult =
  /** The CLI exited 2 with a `REFUSED: <reason>` line; the reason is verbatim. */
  | { kind: 'error'; message: string }
  | { kind: 'layout'; slotted: boolean }
  /** Today's layout: no `slots\state.json`, so nothing was spawned. */
  | { kind: 'no-slots' }
  | { kind: 'refused'; reason: string }
  | { kind: 'started' }
  /** `prepare`: the helper this window started (alive, or how it ended). Status itself is the CLI's. */
  | {
      kind: 'status'
      /** The last switch/back refusal or failure that has not been shown yet. */
      last: JumpLastResult | null
      prepare: { failure: null | string; running: boolean }
      status: JumpStatus
    }
  /** The helper is running and Desktop is closing; it relaunches from the new slot. */
  | { kind: 'switching' }

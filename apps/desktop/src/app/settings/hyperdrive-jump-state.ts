import type { JumpSlot, JumpStatus } from '../../../electron/hyperdrive-jump-types'

export type SpareState = 'building' | 'checks-failed' | 'empty' | 'not-ready' | 'previous' | 'ready'

export interface JumpPanelView {
  active: JumpSlot
  /** Get update ready: nothing is running, and there is something to build. */
  canPrepare: boolean
  /** Go back: the other slot still holds the version this install last ran. */
  canGoBack: boolean
  /** Switch now: the spare copy holds a newer, checked build. */
  canSwitch: boolean
  spare: JumpSlot
  spareState: SpareState
}

const sameSha = (a: null | string, b: null | string): boolean =>
  Boolean(a && b) && (a!.startsWith(b!) || b!.startsWith(a!))

/** The newest history entry. History order is not part of the contract, so order by time. */
export function newestHistoryEntry(status: JumpStatus): JumpStatus['history'][number] | undefined {
  return [...status.history].sort((x, y) => x.at.localeCompare(y.at)).at(-1)
}

export function deriveJumpPanel(status: JumpStatus): JumpPanelView {
  const active = status.slots[status.active]
  const spare = status.slots[status.active === 'A' ? 'B' : 'A']
  const spareHasVersion = Boolean(spare.sha)
  // A copy only runs if it was prepared and its checks passed; without that, Go back would always refuse.
  const spareRunnable = spareHasVersion && spare.prepared && spare.checks_ok
  // The spare still holds exactly the version it last ran: that is Go back, read from the slot, not from history.
  const spareIsPrevious = spareRunnable && spare.last_ran_sha === spare.sha
  const spareNeedsRepair = spareHasVersion && !spareRunnable
  const checked = spare.prepared && spare.checks_ok && Boolean(spare.sha) && !sameSha(spare.sha, active.sha)

  const spareState: SpareState = status.busy
    ? 'building'
    : spareIsPrevious
      ? 'previous'
      : checked
        ? 'ready'
        : spare.prepared && spareHasVersion
          ? 'checks-failed'
          : spareHasVersion
            ? 'not-ready'
            : 'empty'

  const upstream = status.upstream
  const upstreamBuilt = Boolean(upstream && checked && !spareIsPrevious && sameSha(spare.sha, upstream.sha))

  return {
    active,
    canGoBack: !status.busy && spareIsPrevious,
    // A copy that cannot run is repaired by Get update ready, even when upstream is not behind.
    canPrepare: !status.busy && !upstreamBuilt && (spareNeedsRepair || upstream === null || upstream.behind_count > 0),
    canSwitch: !status.busy && !spareIsPrevious && checked,
    spare,
    spareState
  }
}

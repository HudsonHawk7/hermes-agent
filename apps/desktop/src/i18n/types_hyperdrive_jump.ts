/** About: the Hyperdrive Jump panel (update into a spare copy, switch, go back). */
export interface HyperdriveJumpCopy {
  title: string
  notOnJump: string
  loading: string
  unreadable: string
  running: string
  spareCopy: string
  spareEmpty: string
  spareBuilding: string
  spareChecksFailed: string
  /** A saved copy whose environment is gone: it can be seen but not run until Get update ready repairs it. */
  spareNotReady: string
  spareReady: string
  /** The spare copy holds the version this install ran before the last switch. */
  sparePrevious: string
  upToDate: string
  /** A newer version exists upstream; `count` changes behind. */
  behind: (count: number) => string
  restartPending: string
  getReady: string
  switchNow: string
  goBack: string
  confirmSwitchTitle: string
  /** The confirm line shown before Switch; `subject` names the version Desktop reopens on. */
  confirmSwitch: (subject: string) => string
  confirmSwitchAction: string
  confirmBackTitle: string
  confirmBack: (subject: string) => string
  confirmBackAction: string
  closing: string
  /** Desktop was asked to close for a switch and is still open 30 s later. */
  closeStalled: string
  /** The newest history entry finished ok; `subject` names the version now running. */
  outcomeOk: (subject: string) => string
  outcomeRolledBack: (subject: string) => string
  /** `last_failure` with no new history entry: a failed prepare, or a switch the gateway refused to stop for. */
  lastFailure: (failure: string) => string
  /** The rollback itself failed: loud, with a manual way back. */
  outcomeRollbackFailed: string
  /** Replaces the old in-place Update button on a slotted install. */
  updatesViaJump: string
  /** A step was asked for and the helper has not answered yet. */
  starting: string
  refused: (reason: string) => string
  failed: string
}

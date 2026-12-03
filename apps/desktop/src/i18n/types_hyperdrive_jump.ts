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
  /** A step was asked for and the helper has not answered yet. */
  starting: string
  refused: (reason: string) => string
  failed: string
}

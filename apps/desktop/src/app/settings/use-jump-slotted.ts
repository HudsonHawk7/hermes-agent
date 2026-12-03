import { useEffect, useState } from 'react'

/**
 * Is this a Hyperdrive Jump (slotted) install? `null` while that is being read.
 * Fails closed: if the answer cannot be read the install counts as slotted, so the in-place updater is never
 * offered on a layout it could damage. A shell with no jump door cannot be slotted.
 */
export function useJumpSlotted(): boolean | null {
  const [slotted, setSlotted] = useState<boolean | null>(() => (window.hermesDesktop?.jump ? null : false))

  useEffect(() => {
    const jump = window.hermesDesktop?.jump

    if (!jump) {
      setSlotted(false)

      return
    }

    let cancelled = false

    void jump({ action: 'layout' })
      .then(result => !cancelled && setSlotted(result.kind === 'layout' ? result.slotted : true))
      .catch(() => !cancelled && setSlotted(true))

    return () => {
      cancelled = true
    }
  }, [])

  return slotted
}

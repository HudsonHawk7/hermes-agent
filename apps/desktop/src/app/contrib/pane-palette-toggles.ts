import { paletteToggle } from '@/app/command-palette/contrib'
import { FLOATING_PLACEMENT } from '@/components/pane-shell/tree/renderer/floating-rect'
import {
  collapseTreePane,
  isPaneVisible,
  revealTreePane,
  setStripTabHidden
} from '@/components/pane-shell/tree/store'
import { registry } from '@/contrib/registry'
import { translateNow } from '@/i18n'
import { LayoutDashboard } from '@/lib/icons'

interface PaneToggleData {
  hideOnly?: boolean
  placement?: string
}

// Hide-only chrome tabs (sessions / Bots) and every plugin pane that tiles beside the chat get a ⌘K toggle: the
// palette door onto the show/hide the zone menu offers, and the way back to a pane the user lost. A plugin's
// chat-tab panes (placement 'main') are opened and closed with their chat, and floating panes take no zone.
const hasToggle = (pane: { data?: unknown; source?: string }) => {
  const data = pane.data as PaneToggleData | undefined

  if (data?.hideOnly) {
    return true
  }

  return (
    Boolean(pane.source?.startsWith('plugin:')) && data?.placement !== 'main' && data?.placement !== FLOATING_PLACEMENT
  )
}

/**
 * Keep one ⌘K toggle per eligible pane, in step with the panes area. Auto-registered from the registry so a plugin's
 * pane (registered at plugin load, after this module runs) gets its row for free; disposers keep it in step when a
 * plugin unloads. Registry writes during a subscriber callback are safe (the registry snapshots per-area and
 * re-notifies), and re-registering the same palette id replaces the row instead of stacking duplicates.
 */
export function watchPaneToggles(): void {
  const toggles = new Map<string, () => void>()

  const sync = () => {
    const panes = registry.getArea('panes').filter(hasToggle)
    const wanted = new Set(panes.map(c => c.id))

    for (const [paneId, dispose] of toggles) {
      if (!wanted.has(paneId)) {
        dispose()
        toggles.delete(paneId)
      }
    }

    for (const pane of panes) {
      if (toggles.has(pane.id)) {
        continue
      }

      const title = String(pane.title ?? pane.id)
      const hideOnly = Boolean((pane.data as PaneToggleData | undefined)?.hideOnly)

      toggles.set(
        pane.id,
        registry.register(
          paletteToggle({
            id: `strip-tab.${pane.id}`,
            label: translateNow('zones.toggleStripTab', title),
            icon: LayoutDashboard,
            keywords: [title.toLowerCase(), 'tab', 'pane', 'sidebar', 'show', 'hide'],
            // On-screen truth, same contract as the logs toggle.
            get: () => isPaneVisible(pane.id),
            set: visible => {
              if (visible) {
                revealTreePane(pane.id)
              } else if (hideOnly) {
                setStripTabHidden(pane.id, true)
              } else {
                collapseTreePane(pane.id)
              }
            }
          })
        )
      )
    }
  }

  sync()
  registry.subscribeArea('panes', sync)
}

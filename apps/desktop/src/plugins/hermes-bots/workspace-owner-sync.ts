/**
 * The roster selection follows a Bot Mode owner that another surface published.
 *
 * A plugin opens a bot's chat through host.openSession({ workspaceMode: 'bots',
 * workspaceOwnerKey }): the SDK publishes that owner first and strands the open
 * as "superseded" if the owner moves before the chat has hydrated. This plugin,
 * meanwhile, re-publishes ITS selected bot as the owner on every roster refresh
 * while the Bots pane is visible (useReconcileRosterOwner) and on every pane
 * visibility flip. A roster click never meets that fight because it selects
 * the bot before it opens; an open that did not come through the roster has to
 * be adopted the same way, or the 5 s roster refetch cancels it with no word
 * to the user (Force 2.1 PR 302: a companion pick made from another bot's chat
 * never landed).
 */

import { host } from '@hermes/plugin-sdk'

import { $selectedRosterKey, saveSelectedRosterBot } from './bot-state'
import { $lastRoster, botRosterKey } from './data'
import { botWorkspaceOwnerKey } from './routing'
import type { RosterRow } from './types'

/** The roster row a Bot Mode owner key names; null for a group or an unknown owner. */
export function rosterBotForOwnerKey(roster: RosterRow[], ownerKey: null | string | undefined): RosterRow | null {
  if (!ownerKey) {
    return null
  }

  return (Array.isArray(roster) ? roster : []).find(bot => botWorkspaceOwnerKey(bot) === ownerKey) || null
}

/** Select the bot the published owner names, unless it is the selection already.
 *  Returns true when the selection moved. */
export function adoptWorkspaceOwner(ownerKey: null | string | undefined, roster: RosterRow[] = $lastRoster.get()): boolean {
  if (host.state.workspaceMode?.get?.() !== 'bots') {
    return false
  }

  const bot = rosterBotForOwnerKey(roster, ownerKey)

  if (!bot || botRosterKey(bot) === $selectedRosterKey.get()) {
    return false
  }

  saveSelectedRosterBot(bot)

  return true
}

/** Follow the published owner for the plugin's lifetime; returns the unbind.
 *  Reseeds from the current value first (nanostores' listen never replays).
 *  An older host without the atom gets a no-op. */
export function bindWorkspaceOwnerSync(): () => void {
  const store = host.state.workspaceOwnerKey

  if (!store || typeof store.listen !== 'function') {
    return () => undefined
  }

  adoptWorkspaceOwner(store.get())

  return store.listen(key => {
    adoptWorkspaceOwner(key)
  })
}

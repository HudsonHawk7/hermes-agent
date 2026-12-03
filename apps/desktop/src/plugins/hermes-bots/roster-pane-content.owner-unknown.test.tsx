/**
 * GM 12/1: a chat on screen whose bot cannot be named must be SAID, plainly,
 * in the Bots pane. The pane used to keep working as whichever profile the
 * socket was homed on, so a user reading this chat saw another bot's data with
 * no hint that anything was wrong.
 *
 * Real component, real props: the notice is the contract the card asks for.
 */

import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { renderRosterContent } from './roster-pane-content'

const baseProps = {
  b: { roster: { noMatchFilters: 'No bots match these filters.' } },
  staleNotice: null,
  ownerUnknownNotice: null as null | string,
  isLoading: false,
  initialRosterLoading: false,
  listedCount: 1,
  error: null,
  gatewayUp: true,
  refetch: () => undefined,
  allBotsHidden: false,
  hiddenExpanded: false,
  rosterRows: [],
  matchingHiddenBots: [],
  query: '',
  selectedGateway: undefined,
  showGatewaySections: false,
  sortedGroupRows: [],
  gatewaySections: { sections: [] },
  showHiddenSection: false,
  hiddenSectionRef: { current: null },
  hasRosterConstraint: false,
  hiddenBots: [],
  showHiddenRows: false,
  hiddenGatewaySections: [],
  renderBotRow: () => null,
  renderGroupChatSection: () => null,
  renderGatewaySection: () => null,
  renderUserSections: () => null,
  renderHiddenGatewaySection: () => null
}

describe('the Bots pane when the open chat has no bot', () => {
  it('says the chat does not say which bot it belongs to', () => {
    render(
      renderRosterContent({
        ...(baseProps as unknown as Parameters<typeof renderRosterContent>[0]),
        ownerUnknownNotice: 'This chat (sess-1) does not say which bot it belongs to, so Bot Mode stays closed for it.'
      })
    )

    expect(
      screen.getByText(
        'This chat (sess-1) does not say which bot it belongs to, so Bot Mode stays closed for it.'
      )
    ).toBeTruthy()
  })

  it('says nothing when the chat has an owner', () => {
    render(renderRosterContent(baseProps as unknown as Parameters<typeof renderRosterContent>[0]))

    expect(screen.queryByText(/does not say which bot/)).toBeNull()
  })
})

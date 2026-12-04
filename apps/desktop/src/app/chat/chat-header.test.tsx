/**
 * The chat header must read a bot's canonical Bot Chat the same way the tab
 * strip does (#124857 fixed the tab only).
 *
 * The canonical Bot Chat is a HIDDEN row — it never appears in `$sessions` —
 * so the header's row lookup answers null for it. Before this rule the header
 * fell back to "New session" and handed SessionActionsMenu no `renameable`, so
 * it offered Rename against a title the backend refuses to write (#95397, GM
 * 12/1: "This is the bot's canonical Bot Chat — its name is its identity").
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { setWorkspaceOwnerLabel } from '@/components/pane-shell/workspace-scope'
import {
  $activeSessionId,
  $awaitingResponse,
  $busy,
  $contextSuggestions,
  $currentCwd,
  $currentModel,
  $currentProvider,
  $freshDraftReady,
  $gatewayState,
  $messages,
  $selectedStoredSessionId,
  $sessions
} from '@/store/session'
import { $botChatScopes, setSessionTileWorkspaceScope } from '@/store/session-states'

// The menu's only network calls; the header itself imports types from here.
vi.mock('@/hermes', () => ({
  renameSession: vi.fn(() => Promise.resolve({ ok: true })),
  setApiRequestProfile: vi.fn(),
  setSessionUnreadRemote: vi.fn(() => Promise.resolve({ ok: true }))
}))

vi.mock('@/components/assistant-ui/thread', async () => {
  const React = await import('react')

  return { Thread: () => React.createElement('div', { 'data-testid': 'thread' }) }
})
vi.mock('@/components/Backdrop', async () => {
  const React = await import('react')

  return { Backdrop: () => React.createElement('div', { 'data-testid': 'backdrop' }) }
})
vi.mock('@/components/prompt-overlays', () => ({ PromptOverlays: () => null }))
vi.mock('@/components/chat/vibe-hearts', () => ({ COMPOSER_HEART_CONFIG: {}, HeartField: () => null }))
vi.mock('@/lib/model-options', () => ({
  currentModelCapabilities: () => undefined,
  modelOptionsQueryKey: (...parts: unknown[]) => ['model-options', ...parts],
  requestModelOptions: vi.fn(async () => ({ models: [] }))
}))
vi.mock('./chat-drop-overlay', () => ({ ChatDropOverlay: () => null }))
vi.mock('./chat-switch-indicator', () => ({ ChatSwitchIndicator: () => null }))
vi.mock('./composer', () => ({ ChatBar: () => null, ChatBarFallback: () => null }))
vi.mock('./hooks/use-file-drop-zone', () => ({ useFileDropZone: () => ({ dragKind: null, dropHandlers: {} }) }))

const { ChatView } = await import('./index')

const chatProps = {
  gateway: null,
  maxVoiceRecordingSeconds: 120,
  onAddContextRef: () => undefined,
  onAddUrl: () => undefined,
  onAttachDroppedItems: () => undefined,
  onAttachImageBlob: () => undefined,
  onBranchInNewChat: () => undefined,
  onCancel: () => undefined,
  onDeleteSelectedSession: () => undefined,
  onEdit: () => undefined,
  onPasteClipboardImage: () => undefined,
  onPickFiles: () => undefined,
  onPickFolders: () => undefined,
  onPickImages: () => undefined,
  onReload: () => undefined,
  onRemoveAttachment: () => undefined,
  onRetryResume: () => undefined,
  onSteer: () => undefined,
  onSubmit: () => undefined,
  onThreadMessagesChange: () => undefined,
  onToggleSelectedPin: () => undefined,
  onTranscribeAudio: () => undefined
} as unknown as Parameters<typeof ChatView>[0]

function renderChat() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/canonical-1']}>
        <ChatView {...chatProps} />
      </MemoryRouter>
    </QueryClientProvider>
  )
}

/** Radix's dropdown opens on the full mouse sequence, not a bare click. */
function openMenu(trigger: HTMLElement) {
  fireEvent.pointerDown(trigger, { button: 0, pointerType: 'mouse' })
  fireEvent.pointerUp(trigger, { button: 0, pointerType: 'mouse' })
  fireEvent.click(trigger)
}

function headerTrigger() {
  const header = screen.getByTestId('chat-header')
  const trigger = header.querySelector('button')

  if (!trigger) {
    throw new Error('the chat header has no title trigger')
  }

  return trigger as HTMLButtonElement
}

beforeEach(() => {
  $activeSessionId.set('runtime-1')
  $awaitingResponse.set(false)
  $busy.set(false)
  $contextSuggestions.set([])
  $currentCwd.set('/work')
  $currentModel.set('test-model')
  $currentProvider.set('test-provider')
  $freshDraftReady.set(false)
  $gatewayState.set('closed')
  $messages.set([])
  $botChatScopes.set({})
})

afterEach(() => {
  cleanup()
  $activeSessionId.set(null)
  $awaitingResponse.set(false)
  $busy.set(false)
  $contextSuggestions.set([])
  $currentCwd.set('')
  $currentModel.set('')
  $currentProvider.set('')
  $freshDraftReady.set(false)
  $gatewayState.set('idle')
  $messages.set([])
  $selectedStoredSessionId.set(null)
  $sessions.set([])
  $botChatScopes.set({})
})

describe('chat header reads the canonical Bot Chat', () => {
  beforeEach(() => {
    // What Bot Mode records when it opens a bot's canonical chat: mode `bots`,
    // the owner key, and the canonical tab title. The row itself is hidden, so
    // `$sessions` never carries it. There is no tile to record it on — the
    // store remembers the scope beside the tile list for exactly this case
    // (the setter answers false because no tile changed).
    setWorkspaceOwnerLabel('bot:solara', 'Solara')
    setSessionTileWorkspaceScope('canonical-1', {
      workspaceMode: 'bots',
      workspaceOwnerKey: 'bot:solara',
      workspaceTabTitle: 'Bot Chat'
    })

    expect($botChatScopes.get()['canonical-1']?.workspaceTabTitle).toBe('Bot Chat')
    $selectedStoredSessionId.set('canonical-1')
    $sessions.set([])
  })

  it('shows the bot name, never "New session", and offers no identity verb', async () => {
    renderChat()

    const trigger = headerTrigger()

    expect(trigger.textContent).toBe('Solara')
    expect(screen.queryByText('New session')).toBeNull()

    openMenu(trigger)

    expect(await screen.findByRole('menu')).toBeTruthy()

    // The plain line pointing at where nameable chats live, wired to the
    // surface's real new-session action.
    expect(screen.getByText(/Solara's main chat/)).toBeTruthy()

    // Verbs that would rewrite or destroy the identity row are omitted.
    expect(screen.queryByRole('menuitem', { name: /rename/i })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: /^branch/i })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: /archive/i })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: /delete/i })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: /move to project/i })).toBeNull()
    expect(screen.queryByRole('dialog')).toBeNull()

    // The verbs that read (never rewrite) the chat stay.
    expect(screen.getByRole('menuitem', { name: /copy id/i })).toBeTruthy()
    expect(screen.getByRole('menuitem', { name: /^export$/i })).toBeTruthy()
    expect(screen.getByRole('menuitem', { name: /^pin$/i })).toBeTruthy()
  })
})

describe('chat header keeps ordinary sessions ordinary', () => {
  it('still offers Rename for a visible session of the same bot, and the rename goes through', async () => {
    const { renameSession } = await import('@/hermes')

    $selectedStoredSessionId.set('stored-2')
    $sessions.set([{ id: 'stored-2', message_count: 3, title: 'sexy baby' } as never])

    renderChat()

    const trigger = headerTrigger()

    expect(trigger.textContent).toBe('sexy baby')

    openMenu(trigger)

    const rename = await screen.findByRole('menuitem', { name: /rename/i })

    fireEvent.click(rename)

    const dialog = await screen.findByRole('dialog')
    const input = dialog.querySelector('input')

    if (!input) {
      throw new Error('rename dialog has no input')
    }

    fireEvent.change(input, { target: { value: 'Solara Nov trained' } })
    fireEvent.click(screen.getByRole('button', { name: /save|rename/i }))

    await vi.waitFor(() => {
      expect(renameSession).toHaveBeenCalledWith('stored-2', 'Solara Nov trained', undefined)
    })
  })
})

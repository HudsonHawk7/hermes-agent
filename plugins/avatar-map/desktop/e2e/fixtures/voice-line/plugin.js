// Test fixture for call-follows-owner.spec.ts: one pane with one button that speaks a scripted line through the
// host's own spoken-turn doors (host.voice.start, then host.voice.submitLine), the same path the composer mic
// takes once a transcript lands. Loaded only into the spec's isolated sandbox home; never installed anywhere else.
import { Button, COMPOSER_AREAS, host, PANES_AREA } from '@hermes/plugin-sdk'
import { useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

const LINE_KEY = 'hermes.e2e.voiceLine'

function SayLine() {
  const [state, setState] = useState({ phase: 'idle', detail: '' })
  const say = async () => {
    const line = (globalThis.localStorage && localStorage.getItem(LINE_KEY)) || ''
    setState({ phase: 'working', detail: line })
    try {
      const started = await host.voice.start()
      const reply = await host.voice.submitLine(line)
      setState({ phase: 'spoken', detail: JSON.stringify({ started, reply }) })
    } catch (error) {
      setState({ phase: 'error', detail: String((error && error.message) || error) })
    }
  }
  return jsxs('span', { 'data-testid': 'e2e-voice-line', className: 'inline-flex items-center gap-1 text-xs', children: [
    jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'e2e-voice-line-say', onClick: say, children: 'Say line' }),
    jsx('span', { 'data-testid': 'e2e-voice-line-result', 'data-state': state.phase, className: 'max-w-48 truncate', title: state.detail, children: state.phase }),
  ] })
}

export default {
  id: 'e2e-voice-line',
  name: 'Voice line (e2e)',
  description: 'Test fixture: speaks one scripted line through host.voice.start and host.voice.submitLine.',
  register(ctx) {
    // The same button in the composer's action slot (always on the chat screen) and as a right-dock pane.
    return ctx.registerMany([
      { id: 'say', area: COMPOSER_AREAS.actions, order: 20, render: () => jsx(SayLine, {}) },
      {
        id: 'pane', area: PANES_AREA, title: 'Voice line (e2e)',
        data: { placement: 'right', collapsible: true, dock: { pane: 'workspace', pos: 'right' }, width: '240px', minWidth: '200px' },
        render: () => jsx(SayLine, {}),
      },
    ])
  },
}

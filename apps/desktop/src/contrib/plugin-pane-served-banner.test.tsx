import { act, cleanup, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, describe, expect, it } from 'vitest'

import { setPluginRestOwner, setPluginServingMap } from '@/api/plugins'

import { withPluginPaneServedBanner } from './plugin-pane-served-banner'

const Pane = () => <div>PANE BODY</div>

const renderPane = (pluginId: string) => {
  const Wrapped = withPluginPaneServedBanner(pluginId, Pane)

  return render(createElement(Wrapped))
}

afterEach(() => {
  cleanup()
  setPluginRestOwner(null)
  setPluginServingMap(null)
})

describe('a plugin pane says where its data is served from', () => {
  it('(AC2) names the serving profile when the chat profile lacks the plugin', () => {
    setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })
    setPluginServingMap({ served: { kalshi_desk: ['default', 'architect-eval'] }, launch: 'default' })

    renderPane('kalshi_desk')

    expect(screen.getByTestId('plugin-served-banner-kalshi_desk').textContent).toBe('Served from default')
    expect(screen.getByText('PANE BODY')).toBeTruthy()
  })

  it('(AC2) says nothing when the chat profile serves the plugin itself', () => {
    setPluginRestOwner({ connectionId: 'local', profile: 'default' })
    setPluginServingMap({ served: { kalshi_desk: ['default', 'architect-eval'] }, launch: 'default' })

    renderPane('kalshi_desk')

    expect(screen.queryByTestId('plugin-served-banner-kalshi_desk')).toBeNull()
    expect(screen.getByText('PANE BODY')).toBeTruthy()
  })

  it('(AC3) says in words when no profile has the plugin, and repaints when it changes', () => {
    setPluginRestOwner({ connectionId: 'local', profile: 'sabe' })
    setPluginServingMap({ served: { kalshi_desk: [] }, launch: 'default' })

    renderPane('kalshi_desk')

    expect(screen.getByTestId('plugin-served-banner-kalshi_desk').textContent).toContain(
      'No profile has the kalshi_desk plugin turned on'
    )

    act(() => setPluginServingMap({ served: { kalshi_desk: ['default'] }, launch: 'default' }))

    expect(screen.getByTestId('plugin-served-banner-kalshi_desk').textContent).toBe('Served from default')
  })
})

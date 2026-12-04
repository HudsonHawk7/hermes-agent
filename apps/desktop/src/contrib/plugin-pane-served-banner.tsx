import { createElement, type ReactNode, useEffect, useState } from 'react'

import { pluginServedFromLabel, subscribePluginServingMap } from '@/api/plugins'

/**
 * The host-owned strip above a plugin pane that says, in words, where the pane's
 * data comes from. It reads the same serving map the REST fallback uses, so the
 * words and the requests agree. Null when the chat's own profile serves the
 * plugin (nothing to say); the "no profile has it" case is also words, never a
 * blank pane.
 */
function PluginPaneServedBanner({ pluginId }: { pluginId: string }) {
  const [label, setLabel] = useState<null | string>(() => pluginServedFromLabel(pluginId))

  useEffect(() => {
    const update = () => setLabel(pluginServedFromLabel(pluginId))

    update()

    return subscribePluginServingMap(update)
  }, [pluginId])

  if (!label) {
    return null
  }

  return createElement(
    'div',
    {
      className:
        'flex shrink-0 items-center border-b border-(--ui-border) bg-(--ui-bg-secondary) px-2.5 py-1 text-[0.6875rem] text-(--ui-text-tertiary)',
      'data-testid': `plugin-served-banner-${pluginId}`
    },
    label
  )
}

/**
 * Wrap a plugin pane's `render` so the host strip mounts above the plugin's own
 * node, while the plugin component keeps the exact callback identity (and thus
 * its hooks) it had before. `render` is mounted as a component (`createElement`)
 * to match `ContribRender`, so this changes nothing for the plugin body.
 */
export function withPluginPaneServedBanner(pluginId: string, render: () => ReactNode): () => ReactNode {
  return function PluginPaneWithServedBanner(): ReactNode {
    return createElement(
      'div',
      { className: 'flex h-full min-h-0 flex-col' },
      createElement(PluginPaneServedBanner, { pluginId }),
      createElement('div', { className: 'min-h-0 flex-1' }, createElement(render))
    )
  }
}

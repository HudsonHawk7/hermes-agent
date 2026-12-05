import { describe, expect, it } from 'vitest'

import { pluginServedFromLabel, servingProfileFor } from '@/api/plugins'
import { $activeProfile, $profiles } from '@/store/profile'

import { refreshServingMap } from './reconcile-desktop-halves'

const row = (name: string, status: 'enabled' | 'disabled' | 'not enabled') => ({
  description: '',
  name,
  source: 'bundled',
  status,
  version: '1',
})

describe('refreshServingMap: a plugin no profile enables', () => {
  it('is mapped to an empty list, so the pane says no profile has it', async () => {
    $activeProfile.set('default')
    $profiles.set([{ name: 'sabe' } as never])

    const request = async () => ({
      plugins: [row('kalshi_desk', 'disabled'), row('scene-builder', 'disabled')],
    })

    await refreshServingMap(request as never)

    expect(servingProfileFor('kalshi_desk', 'sabe')).toBeNull()
    expect(pluginServedFromLabel('kalshi_desk')).toBe(
      'No profile has the kalshi_desk plugin turned on, so this pane has nothing to read from.'
    )
  })
})

// Still packs page (/packs) and the one Look dropdown used on the call, on Make a pack, on the pack list,
// and on Use this one. A look with no ready clips is listed, disabled, with its reason. The call never
// writes a look; picking one is the only write.
import { Button, Input, SIDEBAR_NAV_AREA, useValue } from '@hermes/plugin-sdk'
import { useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import { atom } from '@hermes/plugin-sdk'
import { NO_CLIPS_YET, PICK_A_LOOK, lookName, optionLabel, selectedLook } from './look.mjs'

export const $packs = atom({ looks: [], look: null, packs: [], name: '', filter: null, setId: '', message: null, error: null })

const patchPacks = changes => $packs.set({ ...$packs.get(), ...changes })

export function LookSelect({ looks, picked, onPick, testId = 'avatar-look', requireReady = true }) {
  const [open, setOpen] = useState(false)
  const rows = Array.isArray(looks) ? looks : []
  const selected = rows.find(row => row.id === picked)
  const label = selected ? selected.name : PICK_A_LOOK
  const red = !selectedLook(picked)
  return jsxs('div', { className: 'relative inline-block', 'data-testid': testId, children: [
    jsx('button', {
      type: 'button', 'data-testid': `${testId}-button`, 'aria-haspopup': 'listbox', 'aria-expanded': open,
      className: `rounded-full border px-2.5 py-1 text-xs ${red ? 'border-red-500 text-red-600' : 'border-(--ui-stroke-secondary)'}`,
      onClick: () => setOpen(!open), children: label
    }),
    open ? jsx('div', {
      role: 'listbox', 'data-testid': `${testId}-menu`,
      className: 'absolute z-30 mt-1 min-w-56 rounded-md border border-(--ui-stroke-secondary) bg-(--ui-bg) py-1 shadow',
      children: rows.map(row => {
        const blocked = requireReady && !row.ready
        return jsx('button', {
          type: 'button', role: 'option', 'data-testid': `${testId}-option-${row.id}`,
          'aria-disabled': blocked, disabled: blocked,
          title: row.ready ? row.name : (row.reason || NO_CLIPS_YET),
          className: `block w-full px-3 py-1.5 text-left text-xs ${blocked ? 'cursor-not-allowed opacity-50' : ''}`,
          onClick: () => { if (blocked) return; onPick(row.id); setOpen(false) },
          children: optionLabel(row)
        }, row.id)
      })
    }) : null
  ] })
}

export function createPacks({ rest, girl }) {
  async function refresh() {
    const state = $packs.get()
    const looks = await rest('/looks')
    const query = state.filter ? `?look=${encodeURIComponent(state.filter)}` : ''
    const listed = await rest(`/packs${query}`)
    patchPacks({ looks: looks.looks || [], packs: listed.packs || [], error: null })
    return looks
  }
  return {
    refresh,
    setLook: look => { patchPacks({ look }); return refresh() },
    setFilter: look => { patchPacks({ filter: look }); return refresh() },
    setName: name => patchPacks({ name }),
    setSetId: setId => patchPacks({ setId }),
    async make() {
      const state = $packs.get()
      if (!state.look) {
        patchPacks({ error: PICK_A_LOOK })
        return
      }
      try {
        await rest('/packs', { method: 'POST', body: { look: state.look, name: state.name } })
        patchPacks({ name: '', message: 'pack made', error: null })
        await refresh()
      } catch (error) {
        patchPacks({ error: String(error && error.message || error) })
      }
    },
    async useThis(packId, stillId) {
      const state = $packs.get()
      if (!state.look) {
        patchPacks({ error: PICK_A_LOOK })
        return
      }
      if (!state.setId) {
        patchPacks({ error: 'a scene set is required' })
        return
      }
      try {
        await rest('/packs/anchor', { method: 'POST', body: { look: state.look, pack: packId, still: stillId, sceneSet: state.setId } })
        patchPacks({ message: 'anchor set', error: null })
      } catch (error) {
        patchPacks({ error: String(error && error.message || error) })
      }
    },
    girl
  }
}

export function PacksPage({ actions }) {
  const state = useValue($packs)
  const filtered = state.filter ? (state.packs || []).filter(pack => pack.look === state.filter) : (state.packs || [])
  return jsxs('div', { 'data-testid': 'avatar-packs', className: 'flex h-full flex-col gap-3 p-3 text-sm', children: [
    jsxs('div', { className: 'flex flex-wrap items-center gap-2', children: [
      jsx('b', { children: 'Still packs' }),
      jsx(LookSelect, { looks: state.looks, picked: state.look, onPick: look => actions.packs.setLook(look), testId: 'avatar-packs-look', requireReady: false }),
      jsx(Input, { value: state.name || '', placeholder: 'pack name', 'data-testid': 'avatar-packs-name',
        onChange: event => actions.packs.setName(event.target.value) }),
      jsx(Button, { size: 'sm', 'data-testid': 'avatar-packs-make', onClick: () => actions.packs.make(), children: 'Make a pack' })
    ] }),
    jsxs('div', { className: 'flex flex-wrap items-center gap-2', children: [
      jsx('span', { className: 'text-xs text-(--ui-text-tertiary)', children: 'Show' }),
      jsx(LookSelect, { looks: state.looks, picked: state.filter, onPick: look => actions.packs.setFilter(look), testId: 'avatar-packs-filter', requireReady: false }),
      jsx(Input, { value: state.setId || '', placeholder: 'scene set for Use this one', 'data-testid': 'avatar-packs-set',
        onChange: event => actions.packs.setSetId(event.target.value) })
    ] }),
    state.error ? jsx('p', { 'data-testid': 'avatar-packs-error', className: 'text-xs text-red-600', children: state.error }) : null,
    state.message ? jsx('p', { 'data-testid': 'avatar-packs-message', className: 'text-xs', children: state.message }) : null,
    jsx('div', { className: 'min-h-0 flex-1 overflow-auto', children: filtered.map(pack => jsxs('div', {
      'data-testid': `avatar-pack-${pack.id}`, className: 'mb-3 rounded-md border border-(--ui-stroke-tertiary) p-2',
      children: [
        jsxs('div', { className: 'mb-1 flex items-baseline gap-2', children: [
          jsx('b', { children: pack.name }),
          jsx('span', { 'data-testid': `avatar-pack-look-${pack.id}`, className: 'text-xs text-(--ui-text-tertiary)', children: pack.look ? lookName(pack.look) : 'no look' })
        ] }),
        (pack.stills || []).map(still => jsxs('div', { className: 'flex items-center gap-2 text-xs', children: [
          jsx('span', { children: still.name || still.id }),
          jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': `avatar-pack-use-${pack.id}-${still.id}`,
            onClick: () => actions.packs.useThis(pack.id, still.id), children: 'Use this one' })
        ] }, still.id))
      ]
    }, pack.id)) })
  ] })
}

export const PACKS_SIDEBAR = { id: 'packs', area: SIDEBAR_NAV_AREA, order: 41,
  data: { path: '/packs', label: 'Still packs', codicon: 'file-media' } }

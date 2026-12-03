// The save sheet over her video. Matches the approved mockup: the new clip plays twice, then three
// buttons and a recipe line. No text field. Relative imports are dropped by build.mjs; media.mjs and
// popup.mjs are earlier in ORDER, so those names are in scope in the bundle.
import { useEffect, useRef } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import { elementSettings, mediaUrl } from './media.mjs'
import { buttons, PLAYS } from './popup.mjs'

const sheetButton = {
  height: '44px', borderRadius: '10px', border: '1px solid #3a3a42', background: '#1c1c22',
  color: '#f4f4f6', fontSize: '15px', fontWeight: 650,
}
const byKey = {
  save: { ...sheetButton, borderColor: '#3ddc84', background: '#143222', color: '#d8ffe8' },
  discard: { ...sheetButton, borderColor: '#e85d5d', background: '#2a1416', color: '#ffd6d6' },
  another: sheetButton,
}

export function SaveOverlay({ popup, onEnded, onChoose, onToggle, onPlayFailed }) {
  const ref = useRef(null)
  const src = mediaUrl(popup && popup.file)
  const settings = elementSettings({ audio: popup && popup.audio })
  useEffect(() => {
    const element = ref.current
    if (!element || !popup || popup.phase !== 'playing' || !src) {
      return undefined
    }
    element.muted = settings.muted
    element.playbackRate = settings.playbackRate
    element.currentTime = 0
    const playing = element.play()
    if (playing && typeof playing.catch === 'function') {
      // a refused save-sheet clip is a visible pill, never a silent swallow (GM 12/1)
      playing.catch(error => { if (onPlayFailed) onPlayFailed(String(error && error.message || error)) })
    }
    return undefined
  }, [popup && popup.playsLeft, popup && popup.phase, src])
  if (!popup) {
    return null
  }
  const choosing = popup.phase === 'choosing'
  const choices = buttons(popup)
  return jsxs('div', {
    'data-testid': 'avatar-save-popup', 'data-popup-phase': popup.phase,
    className: 'absolute inset-0',
    children: [
      src ? jsx('video', {
        ref, src, playsInline: true, autoPlay: true, loop: false, muted: settings.muted,
        onEnded: () => { if (popup.phase === 'playing') onEnded() },
        'data-testid': 'avatar-save-video', className: 'absolute inset-0 h-full w-full object-cover',
      }) : jsx('p', {
        'data-testid': 'avatar-save-missing', className: 'absolute inset-x-3 top-1/2 text-center text-sm',
        style: { color: '#ffd6d6' }, children: 'That clip cannot play in the call.',
      }),
      choosing ? jsx('div', { 'data-testid': 'avatar-save-shade', className: 'absolute inset-0', style: { background: 'rgba(0,0,0,.45)' } }) : null,
      jsxs('div', {
        className: 'absolute inset-x-3 bottom-3 flex flex-col gap-2',
        children: [
          jsx('div', {
            'data-testid': 'avatar-save-plays', className: 'text-center text-xs', style: { color: '#ddd' },
            children: choosing ? 'Played twice' : `Playing ${PLAYS - popup.playsLeft + 1} of ${PLAYS}`,
          }),
          ...choices.map(choice => jsx('button', {
            type: 'button', 'data-testid': `avatar-save-${choice.key}`, 'data-action': choice.key,
            style: byKey[choice.key] || sheetButton, onClick: () => onChoose(choice.key),
            children: choice.label,
          }, choice.key)),
          choosing ? jsx('button', {
            type: 'button', 'data-testid': 'avatar-save-recipe-toggle',
            style: { alignSelf: 'center', background: 'transparent', border: 0, color: '#9ad7ff', fontSize: '13px' },
            onClick: onToggle, children: popup.recipeOpen ? 'Hide recipe' : 'Show recipe',
          }) : null,
          choosing && popup.recipeOpen ? jsx('div', {
            'data-testid': 'avatar-save-recipe', className: 'rounded-lg px-2.5 py-2 text-xs',
            style: { background: 'rgba(20,20,24,.92)', color: '#ddd', lineHeight: 1.4 },
            children: popup.recipe,
          }) : null,
        ],
      }),
    ],
  })
}

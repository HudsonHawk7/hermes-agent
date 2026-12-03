import assert from 'node:assert/strict'
import { test } from 'node:test'

import { buttons, choose, nextOffer, notePlay, openPopup, PLAYS, saveLabel, toggleRecipe } from '../src/popup.mjs'

const RECIPE = 'recipe: minimax-h3-flf2v; LoRAs h3-mystic-xxx-v5 0.5; no music, only our voices and the room'

test('empty words are refused before a label or a popup exists', () => {
  assert.throws(() => saveLabel(''), /words must be what he said/)
  assert.throws(() => saveLabel('   '), /words must be what he said/)
  assert.throws(() => openPopup('', RECIPE), /words must be what he said/)
  assert.throws(() => openPopup('smile for me', '  '), /recipe must be the exact recipe line/)
})

test('the new clip plays twice, and the buttons stay hidden until then', () => {
  let popup = openPopup('smile for me', RECIPE)
  assert.equal(popup.phase, 'playing')
  assert.equal(popup.playsLeft, PLAYS)
  assert.deepEqual(buttons(popup), [])
  assert.throws(() => choose(popup, 'save'), /not one of the three buttons/)
  assert.throws(() => toggleRecipe(popup), /only on the choice/)
  popup = notePlay(popup)
  assert.equal(popup.phase, 'playing')
  assert.equal(popup.playsLeft, 1)
  assert.deepEqual(buttons(popup), [])
  popup = notePlay(popup)
  assert.equal(popup.phase, 'choosing')
  assert.equal(popup.playsLeft, 0)
})

test('the choice is three taps, his words on Save, and the exact recipe behind the toggle', () => {
  let popup = notePlay(notePlay(openPopup('  smile for me  ', RECIPE)))
  const shown = buttons(popup)
  assert.deepEqual(shown.map(item => item.label), [
    'Save as "smile for me"',
    'Make another',
    'Discard',
  ])
  assert.equal(shown.some(item => item.key === 'type'), false, 'there is no typing field')
  assert.deepEqual(choose(popup, 'save'), { key: 'save', label: 'Save as "smile for me"', action: 'approve', words: 'smile for me' })
  assert.deepEqual(choose(popup, 'another'), { key: 'another', label: 'Make another', action: 'queue' })
  assert.deepEqual(choose(popup, 'discard'), { key: 'discard', label: 'Discard', action: 'reject' })
  assert.throws(() => choose(popup, 'type'), /not one of the three buttons/)
  assert.equal(popup.recipeOpen, false)
  assert.equal(popup.recipe, RECIPE, 'the toggle shows the exact line, not a summary')
  popup = toggleRecipe(popup)
  assert.equal(popup.recipeOpen, true)
  assert.equal(popup.recipe, RECIPE)
  popup = toggleRecipe(popup)
  assert.equal(popup.recipeOpen, false)
})

const delivered = {
  id: 'made-smile-01', name: 'smile for me', state: 'pending', file: 'D:\\\\clips\\\\made-smile-01.mp4',
  audio: 'muted', recipe: RECIPE, tags: { source: 'make_move', words: 'smile for me' },
}

test('a pending clip that is not a delivered make_move does not open the sheet', () => {
  const open = { open: true, savePopup: null, seenMoves: {}, set: { sceneSet: 'kitchen-morning' } }
  assert.equal(nextOffer({ ...open, open: false }, [delivered]), null)
  assert.equal(nextOffer(open, [{ ...delivered, tags: {} }]), null)
  assert.equal(nextOffer(open, [{ ...delivered, state: 'ready' }]), null)
  const missing = nextOffer(open, [{ ...delivered, recipe: '' }])
  assert.equal(missing.popup, undefined)
  assert.match(missing.error, /exact recipe/)
  assert.equal(nextOffer({ ...open, savePopup: { phase: 'playing' } }, [delivered]), null)
  assert.equal(nextOffer({ ...open, seenMoves: { 'made-smile-01': true } }, [delivered]), null)
})

test('a delivered make_move opens on his words and the exact recipe', () => {
  const offer = nextOffer(
    { open: true, savePopup: null, seenMoves: {}, set: { sceneSet: 'kitchen-morning' } },
    [delivered])
  assert.equal(offer.popup.words, 'smile for me')
  assert.equal(offer.popup.recipe, RECIPE)
  assert.equal(offer.popup.segment, 'made-smile-01')
  assert.equal(offer.popup.sceneSet, 'kitchen-morning')
  assert.equal(offer.popup.phase, 'playing')
  assert.equal(offer.seenId, 'made-smile-01')
})

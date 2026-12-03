import assert from 'node:assert/strict'
import { test } from 'node:test'

import { LOOK_NAMES, NO_CLIPS_YET, PICK_A_LOOK, canPick, lookName, optionLabel, selectedLook } from '../src/look.mjs'
import { dwellMs, stillDwelling } from '../src/dwell.mjs'

test('no stored look is never replaced with anime or call', () => {
  assert.equal(selectedLook(null), null)
  assert.equal(selectedLook(''), null)
  assert.equal(lookName(null), PICK_A_LOOK)
  assert.equal(LOOK_NAMES.anime, 'Anime')
  assert.equal(LOOK_NAMES.call, 'Realistic')
})

test('a skin with no clips is listed but cannot be picked', () => {
  const row = { id: 'anime', name: 'Anime', ready: false, reason: NO_CLIPS_YET }
  assert.equal(canPick(row), false)
  assert.equal(optionLabel(row), `Anime — ${NO_CLIPS_YET}`)
  assert.equal(canPick({ id: 'call', name: 'Realistic', ready: true, reason: null }), true)
})

test('rest clips loaf for several loops plus a short hold', () => {
  assert.equal(dwellMs(4000), 4000 * 6 + 2000)
  assert.equal(stillDwelling(4000, 4000), true)
  assert.equal(stillDwelling(26000, 4000), false)
})

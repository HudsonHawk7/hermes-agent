import assert from 'node:assert/strict'
import { test } from 'node:test'

import { fitFrame, fitPortrait, frameWord, layoutAllowed, layoutFor, stageBoxes, videoFit } from '../src/layout.mjs'

test('her picture is 3:5 at the full stage height, never wider than the stage (AC 29)', () => {
  assert.deepEqual(fitPortrait(1000, 600), { width: 360, height: 600 })
  assert.deepEqual(fitPortrait(300, 900), { width: 300, height: 500 })
  assert.deepEqual(fitPortrait(0, 0), { width: 0, height: 0 })
})

test('camera off means her alone, big: Split and Small me fall back to Just her (AC 20, AC 31)', () => {
  assert.equal(layoutFor('split', false), 'justHer')
  assert.equal(layoutFor('smallMe', false), 'justHer')
  assert.equal(layoutFor('full', false), 'full')
  assert.equal(layoutFor('split', true), 'split')
  assert.equal(layoutFor('nonsense', true), 'justHer')
  assert.equal(layoutAllowed('split', false), false)
  assert.equal(layoutAllowed('justHer', false), true)
})

test('the stage boxes per layout', () => {
  const stage = { width: 1012, height: 612 }
  assert.deepEqual(stageBoxes('split', stage, true), { mode: 'split', her: { width: 360, height: 600 }, me: { width: 360, height: 600 } })
  const small = stageBoxes('smallMe', stage, true)
  assert.equal(small.me.pip, true)
  assert.deepEqual(small.her, { width: 360, height: 600 })
  assert.deepEqual(stageBoxes('split', stage, false), { mode: 'justHer', her: { width: 360, height: 600 }, me: null })
})

test('the call pane renders a landscape set at 16:9-class proportions and a portrait set stays 3:5', () => {
  const stage = { width: 1280, height: 720 }
  const desk = [1344, 768]
  const home = [768, 1344]
  const landscape = stageBoxes('justHer', stage, false, desk)
  const ratio = landscape.her.width / landscape.her.height
  assert.ok(landscape.her.width > landscape.her.height, `${landscape.her.width}x${landscape.her.height} was forced portrait`)
  assert.ok(Math.abs(ratio - 16 / 9) < 0.05, `${landscape.her.width}x${landscape.her.height} is not 16:9-class`)
  assert.deepEqual(landscape.her, fitFrame(stage.width - 12, stage.height - 12, desk))
  assert.equal(frameWord(desk), 'landscape')
  assert.equal(videoFit(desk), 'contain')
  const portrait = stageBoxes('justHer', stage, false, home)
  assert.deepEqual(portrait.her, fitPortrait(stage.width - 12, stage.height - 12))
  assert.ok(portrait.her.height > portrait.her.width, 'a home call must stay portrait')
  assert.equal(frameWord(home), 'portrait')
  assert.equal(videoFit(home), 'cover')
  assert.deepEqual(stageBoxes('justHer', stage, false), portrait, 'no size still uses the portrait box')
})

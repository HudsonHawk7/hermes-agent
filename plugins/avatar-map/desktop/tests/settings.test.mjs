import assert from 'node:assert/strict'
import { test } from 'node:test'

import { detailsRows, notSetLine, savedLine, setHealth, textFromValue, triFromValue, valueFromText, valueFromTri } from '../src/settings.mjs'

test('the three-state control: null is not set, never a default (AC 28, AC 37)', () => {
  assert.equal(triFromValue(null), 'unset')
  assert.equal(triFromValue(undefined), 'unset')
  assert.equal(triFromValue(true), 'on')
  assert.equal(triFromValue(false), 'off')
  assert.equal(valueFromTri('unset'), null)
  assert.equal(valueFromTri('on'), true)
  assert.equal(valueFromTri('off'), false)
})

test('typed text becomes the value the router checks; empty is not set', () => {
  assert.equal(valueFromText('number', ' 25 '), 25)
  assert.equal(valueFromText('number', 'fast'), 'fast', 'a bad value is sent as typed so the router names the rule')
  assert.equal(valueFromText('fraction', '0.92'), 0.92)
  assert.deepEqual(valueFromText('size', '768 × 1280'), [768, 1280])
  assert.deepEqual(valueFromText('size', '768x1280'), [768, 1280])
  assert.equal(valueFromText('path', ''), null)
  assert.equal(textFromValue('size', [768, 1280]), '768 × 1280')
  assert.equal(textFromValue('number', null), '')
})

test('the red line shows only while a value is empty', () => {
  assert.equal(notSetLine({ set: false }), 'Not set — off')
  assert.equal(notSetLine({ set: true }), null)
})

test('her sets health names the loop that would visibly repeat, the empty set and the unreadable one', () => {
  const library = {
    sceneSets: [{ id: 'kitchen-morning', name: 'Kitchen, morning' }, { id: 'couch-evening', name: 'Couch, evening' }, { id: 'one-rest', name: 'One rest' }],
    segments: [
      { id: 'a', sceneSet: 'kitchen-morning', kind: 'base' }, { id: 'b', sceneSet: 'kitchen-morning', kind: 'base' },
      { id: 'c', sceneSet: 'kitchen-morning', kind: 'spark' }, { id: 'd', sceneSet: 'one-rest', kind: 'base' }
    ],
    problems: { 'broken-set': 'the manifest must be a JSON object' }
  }
  const rows = setHealth(library)
  assert.deepEqual(rows.map(row => [row.id, row.tone]), [['kitchen-morning', 'ok'], ['couch-evening', 'warn'], ['one-rest', 'warn'], ['broken-set', 'error']])
  assert.equal(rows[0].text, '3 clips ready · 2 rest clips, so the loop does not visibly repeat')
  assert.equal(rows[2].text, '1 clip ready · 1 rest clip: she will visibly repeat — make more')
  assert.equal(rows[1].text, '0 clips — Make this set')
  const noRest = setHealth({ sceneSets: [{ id: 's', name: 'S' }], segments: [{ id: 'a', sceneSet: 's', kind: 'spark' }, { id: 'b', sceneSet: 's', kind: 'spark' }] })
  assert.equal(noRest[0].text, '2 clips ready · no rest clip: she cannot rest here — make one', 'never "0 rest clip:"')
  assert.equal(noRest[0].tone, 'warn')
})

test('the save receipt reads in proper words, never "0 setting(s)"', () => {
  assert.equal(savedLine({ ok: true, written: [], unset: [], skipped: ['avatar_map.fps'] }, 'probe'), 'Nothing to save for probe')
  assert.equal(savedLine({ ok: true, written: ['avatar_map.fps'], unset: [], skipped: [] }, 'probe'), 'Saved 1 setting for probe')
  assert.equal(savedLine({ ok: true, written: ['avatar_map.fps'], unset: ['avatar_map.size'], skipped: [] }, 'solara'), 'Saved 2 settings for solara')
})

test('Details lists ids and facts, and the seams toggle resets with the call (AC 32, AC 41)', () => {
  const rows = detailsRows({ playing: 'base-breathe-01', next: 'base-sway-02', queue: ['spark-laugh-01'], voice: 'listening',
    lastError: null, seams: true }, true, { playingAudio: 'sfx', nextLoaded: 'base-sway-02', playbackRate: 1 })
  const byId = Object.fromEntries(rows.map(row => [row.id, row]))
  assert.equal(byId.playing.value, 'base-breathe-01')
  assert.equal(byId.next.value, 'base-sway-02 · loaded')
  assert.equal(byId.queue.value, '1 queued')
  assert.equal(byId.queue.opens, 'spark-laugh-01')
  assert.equal(byId.speed.value, '1.0x, pinned at 1.0x', 'the rate the element reports, not an assumption')
  assert.equal(byId.sound.value, 'sfx (this clip only)')
  const unread = Object.fromEntries(detailsRows({ playing: 'x', next: 'base-sway-02', queue: [], voice: 'listening', seams: false }, true,
    { playingAudio: 'muted', nextLoaded: null, playbackRate: null }).map(row => [row.id, row]))
  assert.equal(unread.next.value, 'base-sway-02 · not loaded yet')
  assert.equal(unread.speed.value, 'no clip element yet (pinned at 1.0x)')
  assert.equal(unread.sound.value, 'muted')
  const twoX = detailsRows({ playing: 'x', next: null, queue: [], voice: 'listening', seams: false }, true, { playbackRate: 2 }).find(r => r.id === 'speed')
  assert.equal(twoX.value, '2.0x, pinned at 1.0x', 'a wrong rate is shown, never hidden')
  assert.equal(byId.folder.value, 'avatar_map.library_dir · set')
  assert.equal(byId.seams.value, 'on')
  assert.equal(byId.seams.note, 'resets when the call ends')
  assert.equal(detailsRows({ playing: null, next: null, queue: [], voice: 'listening', lastError: 'x', seams: false }, false).find(r => r.id === 'folder').value,
    'avatar_map.library_dir · not set')
})

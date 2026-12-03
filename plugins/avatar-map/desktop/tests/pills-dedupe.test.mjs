// UI driver 12/2 (screen 02): the call page showed "1 clip set aside: Hair tuck" twice, side by side, because the set
// is loaded more than once on a call and each load added the same warning. The same words refresh the pill that is
// already up; different words, or the same words after it has gone, are new pills.
import assert from 'node:assert/strict'
import test from 'node:test'
import { createPills, INFO_PILL_MS } from '../src/strip.mjs'

test('the same warning twice is one pill, refreshed, not two side by side', () => {
  const pills = createPills()
  const first = pills.add('warn', '1 clip set aside: Hair tuck', 'score 0.35', 1_000)
  const again = pills.add('warn', '1 clip set aside: Hair tuck', 'score 0.41', 2_000)
  assert.equal(again, first, 'the second add answers with the pill already up')
  assert.equal(pills.list().length, 1)
  assert.equal(pills.list()[0].detail, 'score 0.41', 'the newer detail replaces the older')
  assert.equal(pills.list()[0].at, 2_000, 'the pill is as fresh as its latest cause')
})

test('different words, a different kind, or the same words after the pill faded are new pills', () => {
  const pills = createPills()
  const warn = pills.add('warn', 'clip missing: Smile', 'the file is gone', 0)
  const error = pills.add('error', 'clip missing: Smile', 'the file is gone', 0)
  assert.notEqual(error, warn, 'an error is not folded into a warning with the same words')
  pills.add('warn', 'clip missing: Wave', 'the file is gone', 0)
  assert.equal(pills.list().length, 3)
  pills.expire(INFO_PILL_MS + 1)
  const later = pills.add('warn', 'clip missing: Smile', 'the file is gone', INFO_PILL_MS + 2)
  assert.notEqual(later, warn, 'once the warning faded, the same words are a new pill')
})

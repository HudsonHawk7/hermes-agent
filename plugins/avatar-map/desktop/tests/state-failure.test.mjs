import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadPlugin } from './load-bundle.mjs'

const PILL = 'could not report its state'

async function driveStateFailure() {
  let failing = true
  let releaseFail
  let releaseOk
  const failed = new Promise(resolve => { releaseFail = resolve })
  const recovered = new Promise(resolve => { releaseOk = resolve })
  const { actions } = await loadPlugin({
    onRest: async (path, options) => {
      if (path !== '/state' || !options || options.method !== 'POST') {
        return undefined
      }
      const body = options.body || {}
      const lastError = body.lastError
      if (failing && !lastError) {
        const error = new Error('read ECONNRESET')
        error.code = 'ECONNRESET'
        throw error
      }
      if (lastError === PILL) {
        failing = false
        releaseFail(body)
        return { ok: true, settings: { self_view: false, thinking_spark: false }, setVisible: true }
      }
      if (!failing && !lastError) {
        releaseOk(body)
        return { ok: true, settings: { self_view: false, thinking_spark: false }, setVisible: true }
      }
      throw new Error('unexpected state body')
    },
  })
  const timed = (promise, label) => Promise.race([
    promise,
    new Promise((_, reject) => setTimeout(() => reject(new Error(label)), 1000)),
  ])
  await actions.open()
  const failingBody = await timed(failed, 'failure report never posted')
  const pillsWhile = actions.pills().filter(pill => pill.text === PILL)
  await actions.backToRest()
  const recoveredBody = await timed(recovered, 'recovery report never posted')
  const pillsAfter = actions.pills().filter(pill => pill.text === PILL)
  return {
    cause: 'read ECONNRESET',
    pillWhileFailing: pillsWhile.length > 0,
    pillDetail: pillsWhile[0] ? pillsWhile[0].detail : '',
    failingBody,
    pillAfter: pillsAfter.length > 0,
    recoveredBody,
  }
}

if (process.env.AVATAR_STATE_DRIVE === '1') {
  const result = await driveStateFailure()
  process.stdout.write(JSON.stringify(result))
} else {
  test('a failed POST /state sets the pill and a failure report, then both clear', async () => {
    const result = await driveStateFailure()
    assert.equal(result.pillWhileFailing, true)
    assert.match(result.pillDetail, /read ECONNRESET/)
    assert.equal(result.failingBody.lastError, PILL)
    assert.equal(result.pillAfter, false)
    assert.equal(result.recoveredBody.lastError, null)
  })
}

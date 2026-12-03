import assert from 'node:assert/strict'
import { test } from 'node:test'
import { findAll, findTestId, loadPlugin, textOf } from './load-bundle.mjs'

function click(node) {
  const fn = node && node.props && node.props.onClick
  assert.equal(typeof fn, 'function', 'missing click')
  return fn({ target: { value: node.props.value } })
}

test('a missing styles list names the error and draws no tiles', async () => {
  const err = new Error('force_media.styles_root is not set')
  err.status = 503
  const plugin = await loadPlugin({ stylesFail: err })
  plugin.actions.setScreen('quick')
  const tree = plugin.render()
  assert.match(textOf(findTestId(tree, 'sb-styles-error')), /styles_root/)
  assert.equal(findTestId(tree, 'sb-styles'), null)
})

test('turning a style on posts the id and a draft does not', async () => {
  const plugin = await loadPlugin()
  plugin.actions.setScreen('quick')
  const tree = plugin.render()
  await click(findAll(tree, item => item.props && item.props['data-style'] === 'soft-look')[0])
  assert.match(textOf(plugin.render()), /draft, not a version/)
  assert.equal(plugin.calls.some(call => call.path.endsWith('/active-style')), false)
  await click(findTestId(plugin.render(), 'sb-style-back'))
  await click(findAll(plugin.render(), item => item.props && item.props['data-style'] === 'his-style')[0])
  const posted = plugin.calls.filter(call => call.path.endsWith('/active-style'))
  assert.equal(posted.length, 1)
  assert.deepEqual(posted[0].body, { id: 'his-style' })
})

test('new style writes nothing', async () => {
  const plugin = await loadPlugin()
  const before = plugin.calls.length
  plugin.actions.setScreen('quick')
  click(findTestId(plugin.render(), 'sb-new-style'))
  assert.match(textOf(plugin.render()), /Nothing was written/)
  assert.equal(plugin.calls.length, before)
})

test('rules save posts the edited lines and does not send fromVersion', async () => {
  const plugin = await loadPlugin({
    optionsBody: { groups: { action: ['keep the jacket', 'smile'] } },
  })
  plugin.actions.setScreen('quick')
  await click(findTestId(plugin.render(), 'sb-open-rules'))
  const rules = plugin.render()
  assert.match(textOf(findTestId(rules, 'sb-rules-title')), /His Style v1/)
  click(findAll(rules, item => item.props && item.props['data-add-chip'] === 'smile')[0])
  await click(findTestId(plugin.render(), 'sb-style-save'))
  const posted = plugin.calls.filter(call => call.path.endsWith('/versions') && call.method === 'POST')
  assert.equal(posted.length, 1)
  assert.equal(posted[0].body.fromVersion, undefined)
  assert.equal(posted[0].body.savedBy, 'probe')
  assert.ok(posted[0].body.always.some(row => row.text === 'smile'))
})

test('go back posts fromVersion and leaves the old version on the list', async () => {
  const plugin = await loadPlugin({
    styleDetail: {
      id: 'his-style',
      active: true,
      current: { version: 2, name: 'His Style', always: [], avoid: [], refuseWords: [] },
      versions: [
        { version: 1, name: 'His Style', savedBy: 'gm', always: [], avoid: [], refuseWords: [] },
        { version: 2, name: 'His Style', savedBy: 'gm', always: [], avoid: [], refuseWords: [] },
      ],
      drafts: [],
    },
  })
  plugin.actions.setScreen('quick')
  await click(findTestId(plugin.render(), 'sb-open-history'))
  const history = plugin.render()
  assert.match(textOf(history), /Go back writes a new version/)
  const backs = findAll(history, item => item.props && item.props['data-testid'] === 'sb-go-back')
  assert.equal(backs.length, 1)
  assert.equal(backs[0].props['data-version'], '1')
  await click(backs[0])
  const posted = plugin.calls.filter(call => call.path.endsWith('/versions') && call.method === 'POST')
  assert.deepEqual(posted[0].body, { savedBy: 'probe', fromVersion: 1 })
})

test('turn style off posts null', async () => {
  const plugin = await loadPlugin()
  plugin.actions.setScreen('quick')
  await click(findTestId(plugin.render(), 'sb-style-off-button'))
  const posted = plugin.calls.filter(call => call.path.endsWith('/active-style'))
  assert.deepEqual(posted[0].body, { id: null })
})

function type(node, value) {
  const fn = node && node.props && node.props.onInput
  assert.equal(typeof fn, 'function', 'missing input')
  return fn({ target: { value } })
}

test('new style is a draft loop and never a save', async () => {
  const plugin = await loadPlugin()
  plugin.actions.setScreen('quick')
  assert.equal(plugin.actions.selectLook, undefined)
  click(findTestId(plugin.render(), 'sb-new-style'))
  const opened = plugin.render()
  assert.equal(findTestId(opened, 'sb-looks'), null)
  assert.equal(findTestId(opened, 'sb-quote-clip'), null)
  type(findTestId(opened, 'sb-draft-name'), 'Anime')
  type(findTestId(plugin.render(), 'sb-draft-notes'), 'make an anime version')
  assert.match(textOf(findTestId(plugin.render(), 'sb-draft-notes')), /make an anime version/)
  await click(findTestId(plugin.render(), 'sb-draft-make'))
  const drafted = plugin.render()
  assert.match(textOf(findTestId(drafted, 'sb-draft-diff')), /anime/)
  assert.match(textOf(findTestId(drafted, 'sb-draft-unsaved')), /Nothing saved/)
  assert.match(textOf(findTestId(drafted, 'sb-draft-not-on')), /Not on\./)
  assert.equal(plugin.calls.some(call => call.path.endsWith('/versions')), false)
  assert.equal(plugin.calls.some(call => call.path.endsWith('/save')), false)
  assert.equal(plugin.calls.some(call => call.path.endsWith('/active-style')), false)
  assert.ok(plugin.composerCalls.some(call => /anime/.test(call.text)))
  await plugin.actions.quoteTake('clip', false)
  assert.match(textOf(findTestId(plugin.render(), 'sb-draft-error')), /Quote the still first/)
  assert.equal(plugin.calls.filter(call => call.path.endsWith('/takes')).length, 0)
  await click(findTestId(drafted, 'sb-quote-still'))
  const stilled = plugin.render()
  assert.match(textOf(findTestId(stilled, 'sb-draft-spark')), /12 premiumSpark/)
  assert.ok(findTestId(stilled, 'sb-quote-clip'))
  await click(findTestId(stilled, 'sb-quote-clip'))
  assert.match(textOf(plugin.render()), /not measured/)
  assert.match(textOf(plugin.render()), /style_test_cap is not set/)
  await click(findTestId(plugin.render(), 'sb-again'))
  assert.match(textOf(findTestId(plugin.render(), 'sb-style-unchanged')), /style file was not edited/)
  assert.deepEqual(
    findAll(plugin.render(), item => item.props && item.props['data-take']).map(row => row.props['data-take']),
    ['2', '3'],
  )
  const again = plugin.calls.filter(call => call.path.endsWith('/takes') && call.body && call.body.again)
  assert.equal(again.length, 1)
  assert.equal(again[0].body.kind, 'clip')
  await click(findTestId(plugin.render(), 'sb-thumb-down'))
  assert.ok(findTestId(plugin.render(), 'sb-avoid-chips'))
  await click(findAll(plugin.render(), item => item.props && item.props['data-avoid'] === 'plastic')[0])
  assert.match(textOf(findTestId(plugin.render(), 'sb-draft-feedback')), /plastic/)
  const feedback = plugin.calls.filter(call => call.path.endsWith('/feedback'))
  assert.ok(feedback.some(call => call.body.clips.some(row => row.chips.includes('plastic'))))
  assert.match(textOf(plugin.render()), /style file was not edited/)
  await click(findTestId(plugin.render(), 'sb-draft-save'))
  const saved = plugin.calls.filter(call => call.path.endsWith('/save') && call.method === 'POST')
  assert.equal(saved.length, 1)
  assert.equal(saved[0].body.fromRevision, 1)
  assert.equal(plugin.calls.some(call => call.path.endsWith('/versions')), false)
  assert.equal(plugin.calls.some(call => call.path.endsWith('/active-style')), false)
  const savedTree = plugin.render()
  assert.match(textOf(findTestId(savedTree, 'sb-draft-saved')), /Saved as v1/)
  assert.match(textOf(findTestId(savedTree, 'sb-draft-not-on')), /Not on\./)
  assert.equal(findTestId(savedTree, 'sb-draft-status'), null)
  assert.equal(findTestId(savedTree, 'sb-draft-save'), null)
  assert.equal(/is a draft, not a version/.test(textOf(savedTree)), false)
  assert.match(plugin.composerCalls[plugin.composerCalls.length - 1].text, /Saved as v1/)
  assert.equal(/until Save/.test(plugin.composerCalls[plugin.composerCalls.length - 1].text), false)
  await plugin.actions.saveDraft()
  assert.equal(plugin.calls.filter(call => call.path.endsWith('/save') && call.method === 'POST').length, 1)
  await click(findTestId(plugin.render(), 'sb-send-notes'))
  assert.ok(plugin.composerCalls.some(call => call.text === 'make an anime version'))
  assert.equal(plugin.calls.filter(call => call.path.endsWith('/styles/drafts')).length, 1)
})

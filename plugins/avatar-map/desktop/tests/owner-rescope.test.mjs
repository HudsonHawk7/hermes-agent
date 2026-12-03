// The pane re-scopes when the GM moves to another bot's chat, and only then. The host's focusedSessionOwner is a
// computed atom that hands out a fresh object on every session-list change (an unread count, a title, a turn), so a
// re-scope keyed on the event alone re-read the pane and rebuilt her player mid-call on every refresh. And the reads
// are async: a slow answer for the chat the GM left must never land on the chat he is on.
import assert from 'node:assert/strict'
import test from 'node:test'
import { scopeFromRoster } from '../../../desktop_shared/companion-chooser.mjs'
import { loadPlugin } from './load-bundle.mjs'

const settle = () => new Promise(resolve => setTimeout(resolve, 20))

function walk(node, visit) {
  if (!node || typeof node !== 'object') return
  if (Array.isArray(node)) {
    node.forEach(item => walk(item, visit))
    return
  }
  visit(node)
  if (typeof node.type === 'function') walk(node.type(node.props || {}), visit)
  walk(node.props && node.props.children, visit)
}

function findTestId(node, id) {
  let found = null
  walk(node, item => {
    if (!found && item.props && item.props['data-testid'] === id) found = item
  })
  return found
}

const tile = loaded => loaded.contributions.find(item => item.area === 'panes').render()
const publishOwner = owner => { for (const fn of globalThis.__avatarOwnerListeners) fn(owner) }
const ROSTER = {
  desk: {},
  solara: { companion: { slug: 'solara' }, avatar_map: { library_dir: 'D:/companions/solara' } },
}

test('the same owner published again (a session-list refresh) re-reads nothing and keeps her call', async () => {
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'solara', focused: 'solara' })
  await settle()
  await loaded.actions.open()
  await settle()
  const before = loaded.calls.length
  publishOwner({ profile: 'solara', route: 'primary' })
  publishOwner({ profile: 'solara', route: 'primary' })
  await settle()
  assert.deepEqual(loaded.calls.slice(before).map(call => call.path), [],
    'no scope, looks or clips read for an owner the pane is already on (a set reload rebuilds her player mid-call)')
})

test("a slow answer for the chat the GM left never lands on the chat he is on", async () => {
  let release = null
  const onRest = path => {
    if (path !== '/companions' || globalThis.__avatarProfile !== 'desk' || release) return undefined
    const answer = scopeFromRoster(ROSTER, 'desk')
    return new Promise(resolve => { release = () => resolve(answer) })
  }
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk', focused: 'desk', onRest })
  await settle()
  assert.equal(typeof release, 'function', "the desk chat's scope read is still in flight")
  globalThis.__avatarFocused = 'solara'
  globalThis.__avatarProfile = 'solara'
  publishOwner({ profile: 'solara', route: 'primary' })
  await settle()
  assert.equal(findTestId(tile(loaded), 'companion-chooser'), null, "her chat is a companion's: no chooser")
  release()
  await settle()
  assert.equal(findTestId(tile(loaded), 'companion-chooser'), null,
    "the desk chat's late answer (a chooser for desk) does not land on her pane")
})

// RED for the Architect rule (12/1 09:32 and 09:40): picking a companion must open that bot's EXISTING chat.
// host.newChat(profile) creates a fresh chat AND switches the whole app's profile, so it is forbidden here.
// A pick with no existing chat shows a visible error pill and creates nothing. A null focused owner also shows a pill.
import assert from 'node:assert/strict'
import test from 'node:test'
import { loadPlugin } from './load-bundle.mjs'

const ROSTER = {
  desk: {},
  solara: { companion: { slug: 'solara' }, avatar_map: { library_dir: 'D:/companions/solara' } },
  aura: { companion: { slug: 'evening-aura' }, avatar_map: { library_dir: 'D:/companions/aura' } },
}

function walk(node, visit) {
  if (!node || typeof node !== 'object') return
  if (Array.isArray(node)) {
    node.forEach(item => walk(item, visit))
    return
  }
  visit(node)
  if (typeof node.type === 'function') walk(node.type(node.props || {}), visit)
  walk(node.props && node.props.children, visit)
  walk(node.props && node.props.action, visit)
}

function pickButton(row) {
  let found = null
  walk(row, item => {
    if (!found && typeof (item.props && item.props.onClick) === 'function') found = item
  })
  return found
}

function choices(node) {
  const rows = []
  walk(node, item => {
    if (item.props && item.props['data-testid'] === 'companion-choice') rows.push(item)
  })
  return rows
}

function renderTile(loaded) {
  return loaded.contributions.find(item => item.area === 'panes').render()
}

const settle = () => new Promise(resolve => setTimeout(resolve, 20))

// Her Bot Chat on the gateway door; every other bot has none.
const botChatFor = (owner, id) => (method, params) => {
  if (method === 'session.list') {
    return Promise.resolve({ sessions: params.profile === owner && params.include_hidden === true ? [{ id, title: 'Bot Chat', hidden: true }] : [] })
  }
  if (method === 'plugins.manage') return Promise.resolve({ plugins: [{ key: 'avatar-map', name: 'avatar-map', status: 'enabled' }] })
  if (method === 'config.get') return Promise.resolve({ config: { avatar_map: { library_dir: 'D:/companions/probe' }, companion: { slug: 'probe' } } })
  return Promise.resolve({})
}

test('picking a companion opens her existing chat and never calls newChat', async () => {
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk', focused: 'desk', hostRequest: botChatFor('solara', 'solara-chat-7') })
  const solara = choices(renderTile(loaded)).find(row => row.props['data-profile'] === 'solara')
  pickButton(solara).props.onClick()
  await settle()
  assert.deepEqual(globalThis.__avatarSwitched, [], 'newChat must never be called on a pick (it switches the app profile)')
  assert.ok(globalThis.__avatarNav.includes('session:solara-chat-7'), 'the pick opens her existing chat id')
})

// Found on the real host (t_13c62249, 12/1): a bot's forever chat is born HIDDEN and the visible listing never
// returns it, so the pick found nothing; and a plain openSession({ profile }) is not a Bot Mode open. The pick
// must look the way the roster looks (session.list, include_hidden, title "Bot Chat") and open the way the
// roster opens (workspaceMode 'bots' under her owner key).
test('the pick finds her hidden Bot Chat and opens it as a Bot Mode open', async () => {
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk', focused: 'desk',
    hostRequest: (method, params) => {
      if (method === 'session.list') {
        const hers = params.profile === 'solara' && params.include_hidden === true
        return Promise.resolve({ sessions: hers ? [{ id: 'solara-bot-chat', title: 'Bot Chat', hidden: true }] : [] })
      }
      if (method === 'plugins.manage') return Promise.resolve({ plugins: [{ key: 'avatar-map', name: 'avatar-map', status: 'enabled' }] })
      if (method === 'config.get') return Promise.resolve({ config: { avatar_map: { library_dir: 'D:/companions/probe' }, companion: { slug: 'probe' } } })
      return Promise.resolve({})
    },
    listPersistedSessions: async () => ({ sessions: [], total: 0 }) })
  const solara = choices(renderTile(loaded)).find(row => row.props['data-profile'] === 'solara')
  pickButton(solara).props.onClick()
  await settle()
  const listing = globalThis.__avatarRpc.find(call => call.method === 'session.list')
  assert.ok(listing, 'the pick lists her sessions through the gateway door')
  assert.equal(listing.params.include_hidden, true, 'hidden sessions are included: the forever chat is born hidden')
  assert.equal(listing.params.title, 'Bot Chat', 'the exact registry title is asked for')
  const opened = globalThis.__avatarOpened.find(entry => entry.id === 'solara-bot-chat')
  assert.ok(opened, 'her Bot Chat is the session opened')
  assert.equal(opened.opts.workspaceMode, 'bots', 'opened as a Bot Mode open, the way the roster opens it')
  assert.equal(opened.opts.workspaceOwnerKey, 'bot:solara', "under her owner key")
  assert.equal(opened.opts.profile, 'solara')
  assert.deepEqual(globalThis.__avatarSwitched, [], 'newChat is never called')
})

// The Bots roster on a v2 Desktop keys her row by connection; the pick's owner key must name the same row, or the
// roster cannot adopt the open and strands it as superseded.
test('on a window that reports its connection the pick opens her chat under the connection-qualified owner key', async () => {
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk', focused: 'desk', connectionId: 'local',
    hostRequest: botChatFor('solara', 'solara-bot-chat') })
  const solara = choices(renderTile(loaded)).find(row => row.props['data-profile'] === 'solara')
  pickButton(solara).props.onClick()
  await settle()
  const opened = globalThis.__avatarOpened.find(entry => entry.id === 'solara-bot-chat')
  assert.ok(opened, 'her Bot Chat is opened')
  assert.equal(opened.opts.workspaceOwnerKey, 'bot:local::solara', 'the roster row key: bot:<connection>::<profile>')
})

// A gateway that ignores the exact-title filter answers with its recency window: a cron run or a subagent row is
// not her chat. Only her Bot Chat is her chat: a visible session opened under her owner key would wear the Bot
// Chat tab without being it, so with no Bot Chat nothing is opened and the pane says so.
test('a listing that ignores the title filter never hands the pick another session', async () => {
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk', focused: 'desk',
    hostRequest: (method, params) => {
      if (method === 'session.list') return Promise.resolve({ sessions: [{ id: 'solara-cron-9', title: 'Nightly digest', hidden: true }] })
      if (method === 'plugins.manage') return Promise.resolve({ plugins: [{ key: 'avatar-map', name: 'avatar-map', status: 'enabled' }] })
      if (method === 'config.get') return Promise.resolve({ config: { avatar_map: { library_dir: 'D:/companions/probe' }, companion: { slug: 'probe' } } })
      return Promise.resolve({})
    },
    listPersistedSessions: async (_route, { profile }) =>
      profile === 'solara' ? { sessions: [{ id: 'solara-chat-7' }], total: 1 } : { sessions: [], total: 0 } })
  const solara = choices(renderTile(loaded)).find(row => row.props['data-profile'] === 'solara')
  pickButton(solara).props.onClick()
  await settle()
  assert.equal(globalThis.__avatarOpened.some(entry => entry.id === 'solara-cron-9'), false, 'an untitled row is never opened as her chat')
  assert.deepEqual(globalThis.__avatarOpened, [], 'her newest visible session is not her Bot Chat and is never opened as one')
  const errors = loaded.actions.pills().filter(pill => pill.kind === 'error')
  assert.ok(errors.some(pill => /no chat for solara/.test(pill.text)), 'the pane says she has no chat to open')
})

// The roster fails closed on a failed registry read; so does the pick. A broken listing is said, never read as
// "she has no chat".
test('a failed listing is said out loud and opens nothing', async () => {
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk', focused: 'desk',
    hostRequest: (method) => {
      if (method === 'session.list') return Promise.reject(new Error('gateway unavailable'))
      if (method === 'plugins.manage') return Promise.resolve({ plugins: [{ key: 'avatar-map', name: 'avatar-map', status: 'enabled' }] })
      if (method === 'config.get') return Promise.resolve({ config: { avatar_map: { library_dir: 'D:/companions/probe' }, companion: { slug: 'probe' } } })
      return Promise.resolve({})
    },
    listPersistedSessions: async () => ({ sessions: [{ id: 'solara-chat-7' }], total: 1 }) })
  const solara = choices(renderTile(loaded)).find(row => row.props['data-profile'] === 'solara')
  pickButton(solara).props.onClick()
  await settle()
  assert.deepEqual(globalThis.__avatarOpened, [], 'nothing is opened on a failed listing')
  const errors = loaded.actions.pills().filter(pill => pill.kind === 'error')
  assert.ok(errors.some(pill => /solara/.test(pill.text) && /gateway unavailable/.test(pill.detail || '')), 'the pill names her and says why')
})

test('a pick with no existing chat shows an error pill and creates nothing', async () => {
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk', focused: 'desk',
    listPersistedSessions: async () => ({ sessions: [], total: 0 }) })
  const aura = choices(renderTile(loaded)).find(row => row.props['data-profile'] === 'aura')
  pickButton(aura).props.onClick()
  await settle()
  assert.deepEqual(globalThis.__avatarSwitched, [], 'no chat is created')
  assert.equal(globalThis.__avatarNav.some(p => String(p).startsWith('session:')), false, 'no session is opened')
  const errors = loaded.actions.pills().filter(pill => pill.kind === 'error')
  assert.ok(errors.some(pill => /aura/.test(pill.text)), 'the failed pick shows an error pill naming the profile')
})

test('a null focused owner shows an error pill and never reads the gateway home profile', async () => {
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk', focused: null })
  renderTile(loaded)
  await settle()
  const errors = loaded.actions.pills().filter(pill => pill.kind === 'error')
  assert.ok(errors.some(pill => /owner/i.test(pill.text)), 'an unknown chat owner is said out loud, not hidden')
})

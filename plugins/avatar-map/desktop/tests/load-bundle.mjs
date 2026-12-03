// Loads the committed plugin.js the way Hermes does (one blob, base-less module URL) with the SDK, React and the
// jsx runtime stubbed, and hands back the plugin's `actions`, the gateway event handlers it registered and every
// REST call it made — so the wiring in plugin.mjs (not only the pure modules) is driven by tests.
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { scopeFromRoster } from '../../../desktop_shared/companion-chooser.mjs'

export const PLUGIN = join(dirname(fileURLToPath(import.meta.url)), '..', 'plugin.js')

const clip = (id, name, kind, anchorIn, anchorOut, state = 'ready', audio = 'muted') =>
  ({ id, name, kind, anchorIn, anchorOut, durationMs: 3000, loopable: kind === 'base', audio, tags: {}, file: `D:\\clips\\${id}.mp4`, state })

export const KITCHEN = {
  ok: true, sceneSet: 'kitchen-morning', name: 'Kitchen, morning', fps: 10, size: [96, 160], primaryAnchor: 'A0',
  anchors: { A0: { name: 'Resting', still: 'D:\\clips\\A0.png' }, A1: { name: 'Leaning in', still: 'D:\\clips\\A1.png' } },
  segments: [
    clip('base-breathe-01', 'Breathe', 'base', 'A0', 'A0'), clip('base-sway-02', 'Sway', 'base', 'A0', 'A0'),
    clip('spark-laugh-01', 'Laugh', 'spark', 'A0', 'A0'), clip('closer-lean-01', 'Lean in', 'closer', 'A0', 'A1'),
    clip('closer-smile-01', 'Smile', 'closer', 'A1', 'A1', 'missing'), clip('closer-lean-back', 'Lean back', 'closer', 'A1', 'A0'),
    // the stall-row fixture: an mpeg4 clip Chromium refuses (MEDIA_ERR_SRC_NOT_SUPPORTED), so it never becomes ready
    clip('closer-freeze-01', 'Freeze close', 'closer', 'A0', 'A1'),
    clip('bridge-to-couch', 'To the couch', 'bridge', 'A0', 'C0')
  ],
  weights: {}, settings: { self_view: false, thinking_spark: false, live_lipsync: false }, problems: {}, hiddenProblems: 0
}

export const COUCH = {
  ok: true, sceneSet: 'couch-evening', name: 'Couch, evening', fps: 10, size: [96, 160], primaryAnchor: 'C0',
  anchors: { C0: { name: 'On the couch', still: 'D:\\clips\\C0.png' } },
  segments: [clip('couch-rest-01', 'Settle', 'base', 'C0', 'C0'), clip('couch-rest-02', 'Lounge', 'base', 'C0', 'C0')],
  weights: {}, settings: { self_view: false, thinking_spark: false, live_lipsync: false }, problems: {}, hiddenProblems: 0
}

export async function loadPlugin({ sets = { 'kitchen-morning': KITCHEN, 'couch-evening': COUCH }, stateAnswer = null, savedRoutes = {}, onRest = null, setSettings, roster = null, profile = null, focused = profile || 'probe', hostRequest = null, listPersistedSessions = null, workspaceMode = null, connectionId = null } = {}) {
  // null = a Desktop without host.state.workspaceMode (the atom is then absent, as on an older host)
  globalThis.__avatarWorkspaceMode = workspaceMode
  // null = the window reports no connection (the legacy `bot:<profile>` owner key)
  globalThis.__avatarConnectionId = connectionId
  const folder = mkdtempSync(join(tmpdir(), 'avatar-map-wiring-'))
  const hookBag = { i: 0, values: [] }
  globalThis.__avatarHookBags = globalThis.__avatarHookBags || {}
  const hookBagId = 'h' + Math.random().toString(16).slice(2); globalThis.__avatarHookBagId = hookBagId
  globalThis.__avatarHookBags[globalThis.__avatarHookBagId] = hookBag
  const navigations = []
  const sdk = join(folder, 'sdk.mjs')
  writeFileSync(sdk, [
    'export const host = { navigate: path => globalThis.__avatarNav.push(path), openSession: async (id, opts) => { globalThis.__avatarNav.push(`session:${id}`); (globalThis.__avatarOpened ||= []).push({ id, opts }); if (opts && opts.profile) { globalThis.__avatarFocused = opts.profile; globalThis.__avatarProfile = opts.profile; for (const fn of (globalThis.__avatarOwnerListeners || [])) fn({ profile: opts.profile, route: "primary" }) } },',
    '  newChat: async profile => { globalThis.__avatarSwitched.push(profile); globalThis.__avatarProfile = profile; globalThis.__avatarFocused = profile },',
    '  request: (method, params) => { globalThis.__avatarRpc.push({ method, params }); if (globalThis.__avatarHostRequest) return globalThis.__avatarHostRequest(method, params); if (method === "plugins.manage") return Promise.resolve({ plugins: [{ key: "avatar-map", name: "avatar-map", status: "enabled" }] }); if (method === "config.get") return Promise.resolve({ config: { avatar_map: { library_dir: "D:/companions/probe" }, companion: { slug: "probe" } } }); return Promise.resolve({}) },',
    '  profiles: { list: async () => ({ profiles: Object.keys(globalThis.__avatarRoster || {}).map(name => ({ name, display_name: name, path: "" })) }) },',
    '  requestProfile: async () => { throw new Error("requestProfile is a gateway call, not a config read") },',
    '  listPersistedSessions: async (route, opts) => (globalThis.__avatarListPersisted ? globalThis.__avatarListPersisted(route, opts) : { sessions: [], total: 0 }),',
    '  state: { profile: { get: () => globalThis.__avatarProfile || null }, focusedSessionProfile: { get: () => globalThis.__avatarFocused || "probe" }, focusedSessionOwner: { get: () => (globalThis.__avatarFocused == null ? null : ({ profile: globalThis.__avatarFocused, route: "primary", ...(globalThis.__avatarConnectionId ? { connectionId: globalThis.__avatarConnectionId } : {}) })), subscribe: fn => { (globalThis.__avatarOwnerListeners ||= []).push(fn); return () => {} } }, busy: { get: () => false }, focusedStoredSessionId: { get: () => "s-42" }, ...(globalThis.__avatarWorkspaceMode ? { workspaceMode: { get: () => globalThis.__avatarWorkspaceMode } } : {}) },',
    '  voice: { conversation: () => globalThis.__avatarVoiceConversation || null,',
    '    subscribe: fn => { globalThis.__avatarVoiceSubscribe = fn; return () => {} },',
    '    playback: () => globalThis.__avatarVoicePlayback || null } }',
    'export const atom = value => ({ value, get() { return this.value }, set(v) { this.value = v }, listen() { return () => {} }, subscribe() { return () => {} } })',
    'export const useValue = a => a.get()',
    'export const cn = (...parts) => parts.filter(Boolean).join(" ")',
    'export const Button = () => null', 'export const Codicon = () => null', 'export const Tip = () => null',
    'export const Input = () => null', 'export const ListRow = () => null', 'export const SegmentedControl = () => null',
    'export const Popover = () => null', 'export const PopoverContent = () => null', 'export const PopoverTrigger = () => null',
    'export const ROUTES_AREA = "routes"', 'export const PANES_AREA = "panes"',
    'export const SIDEBAR_NAV_AREA = "sidebar.nav"',
    'export const STATUSBAR_AREAS = { left: "statusBar.left", right: "statusBar.right" }',
    'export const COMPOSER_AREAS = { actions: "composer.actions" }',
    'export const pluginSettingsHref = plugin => `/settings?plugin=${plugin}`',
    ''].join('\n'))
  const react = join(folder, 'react.mjs')
  writeFileSync(react, 'export const useEffect = () => {}\nexport const useRef = () => ({ current: null })\nconst bag = globalThis.__avatarHookBags[' + JSON.stringify(hookBagId) + ']; export const useState = v => { const i = bag.i++; if (!(i in bag.values)) bag.values[i] = v; return [bag.values[i], nv => { bag.values[i] = typeof nv === (function(){}).constructor.name.toLowerCase() ? nv(bag.values[i]) : nv }]; }\nexport const useCallback = f => f\nexport const useMemo = f => f()\n')
  const jsx = join(folder, 'jsx.mjs')
  // the real react/jsx-runtime signature is (type, props, key): a third argument is a KEY, never children, so an
  // array passed there silently drops the children. Fail the suite instead of rendering an empty page.
  writeFileSync(jsx, [
    'export const jsx = (type, props, key) => {',
    '  if (Array.isArray(key)) {',
    "    throw new Error('jsx/jsxs third argument is the key, not children — pass children in props.children')",
    '  }',
    '  return { type, props, key }',
    '}',
    'export const jsxs = jsx',
    ''
  ].join('\n'))
  globalThis.__avatarNav = navigations
  globalThis.__avatarOpened = []
  globalThis.__avatarRpc = []
  globalThis.__avatarHostRequest = hostRequest
  globalThis.__avatarListPersisted = listPersistedSessions
  globalThis.__avatarRoster = roster
  globalThis.__avatarProfile = profile

  globalThis.__avatarFocused = focused
  globalThis.__avatarOwnerListeners = []
  globalThis.__avatarSwitched = []
  globalThis.__avatarVoiceSubscribe = null
  globalThis.__avatarVoicePlayback = null
  globalThis.__avatarVoiceConversation = null
  const rewritten = readFileSync(PLUGIN, 'utf8')
    .replace("'@hermes/plugin-sdk'", `'${pathToFileURL(sdk).href}'`)
    .replace("'react/jsx-runtime'", `'${pathToFileURL(jsx).href}'`)
    .replace(/from 'react'/g, `from '${pathToFileURL(react).href}'`)
  // a fresh module per load, so every test starts with its own plugin state
  const url = `data:text/javascript;base64,${Buffer.from(`${rewritten}\n// ${Math.random()}`, 'utf8').toString('base64')}`
  const plugin = (await import(url)).default
  rmSync(folder, { recursive: true, force: true })
  const calls = []
  const routes = { ...savedRoutes }
  const handlers = {}
  const contributions = []
  const ctx = {
    register: c => { contributions.push(c); return () => {} },
    registerMany: cs => { contributions.push(...cs); return () => {} },
    registerSettingsPage: () => () => {},
    onEvent: (type, fn) => { handlers[type] = fn; return () => {} },
    onDispose: () => {},
    setInterval: () => () => {},
    setTimeout: () => () => {},
    rest: async (path, opts = {}) => {
      calls.push({ path, method: opts.method || 'GET', body: opts.body })
      if (onRest) {
        const replaced = await onRest(path, opts)
        if (replaced !== undefined) return replaced
      }
      if (path === '/looks' || path.startsWith('/looks?')) {
        return { ok: true, picked: 'call', looks: [
          { id: 'anime', name: 'Anime', ready: false, reason: 'no clips yet: make a still pack in this look' },
          { id: 'call', name: 'Realistic', ready: true, reason: null }
        ] }
      }
      if (path === '/look' && (opts.method === 'PUT' || opts.method === 'POST')) {
        return { ok: true, picked: opts.body && opts.body.look, looks: [] }
      }
      if (path.startsWith('/packs')) {
        return { ok: true, packs: [] }
      }
      if (path === '/companions') return scopeFromRoster(globalThis.__avatarRoster, globalThis.__avatarProfile)
      if (path.startsWith('/clips')) {
        const params = new URL(`x:${path}`).searchParams
        const wanted = params.get('sceneSet') || 'kitchen-morning'
        const look = params.get('look')
        const pack = (look && sets[`${look}:${wanted}`]) || sets[wanted]
        if (!pack) {
          throw new Error(`no set named ${wanted} in the call library`)
        }
        const withFixture = globalThis.__avatarClipsFixture ? { ...pack, fixture: true } : pack
        return setSettings ? { ...withFixture, settings: { ...withFixture.settings, ...setSettings } } : withFixture
      }
      if (path === '/state') {
        const base = stateAnswer || { ok: true, settings: { self_view: false, thinking_spark: false, live_lipsync: false }, setVisible: true }
        return setSettings ? { ...base, settings: { ...base.settings, ...setSettings } } : base
      }
      // Her moves: the set list, and the named routes saved beside one set (a save answers with the whole map)
      if (path.startsWith('/library')) {
        return { ok: true, sceneSets: Object.entries(sets).filter(([key]) => !key.includes(':')).map(([, set]) => ({ id: set.sceneSet, name: set.name, private: false,
          anchors: Object.fromEntries(Object.entries(set.anchors).map(([id, anchor]) => [id, anchor.name])) })), segments: [] }
      }
      if (path.startsWith('/routes')) {
        const wanted = new URL(`x:${path}`).searchParams.get('sceneSet') || 'kitchen-morning'
        if (opts.method === 'PUT') {
          routes[wanted] = { ...(routes[wanted] || {}), ...opts.body.routes }
        }
        return { ok: true, sceneSet: wanted, routes: routes[wanted] || {} }
      }
      return { ok: true }
    },
    storage: { get: (k, d) => d, set: () => {} }
  }
  plugin.register(ctx)
  await new Promise(resolve => setTimeout(resolve, 0))
  const route = contributions.find(c => c.area === 'routes')
  const actions = route.render().props.actions
  return { actions, handlers, calls, navigations, contributions, beginRender: () => { hookBag.i = 0 } }
}

export const acks = calls => calls.filter(c => c.path === '/ack').map(c => c.body)

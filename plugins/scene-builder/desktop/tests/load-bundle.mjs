// Loads the committed plugin.js the way Hermes does (one blob, base-less module URL) with the SDK, React and the
// jsx runtime stubbed. REST goes through ctx.rest only (Holocron #5010).
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { scopeFromRoster } from '../../../desktop_shared/companion-chooser.mjs'

export const PLUGIN = join(dirname(fileURLToPath(import.meta.url)), '..', 'plugin.js')

export const H3_MIX = {
  id: 'judsons-h3-mix',
  name: 'H3 mix',
  pinned: true,
  readOnly: true,
  kind: 'video',
  lookId: 'real',
  engine: {
    model: 'minimax-h3-i2v',
    seconds: 10,
    size: { portrait: [768, 1344], landscape: [1344, 768] },
    loras: [
      { id: 'h3-mystic-xxx-v5', name: 'Mystic X v5', strength: 0.5 },
      { id: 'h3-better-motion', name: 'Better Motion', strength: 0.6 },
      { id: 'h3-vbvr-video-reasoning', name: 'VBVR Video Reasoning', strength: 0.8 },
    ],
  },
}

export const SPARK_ONE = { perPart: 162, total: 162, unit: 'Spark' }
// The grid the live CLI stated for minimax-h3-i2v (124 + n×17 frames at 24 fps), as the server rounds it.
export const GRID_SECONDS = [5.17, 5.88, 6.58, 7.29, 8.0, 8.71, 9.42, 10.12, 10.83, 11.54, 12.25, 12.96, 13.67, 14.38, 15.08]
export const GRID = GRID_SECONDS.map((seconds, n) => ({ frames: 124 + n * 17, seconds }))
// What GET /limits answers for the pinned mix's model; tests pass limitsBody: new Error(...) for the no-grid case.
export const LIMITS_H3 = { model: 'minimax-h3-i2v', fps: 24, framesMin: 124, framesStep: 17, secondsMin: 5.17, secondsMax: 15.08, durations: GRID }

export const SENT_RECIPE = {
  schema: 'force.scene.sent.v1',
  model: 'minimax-h3-i2v',
  loras: [
    { id: 'h3-mystic-xxx-v5', strength: 0.5, trigger: 'myst1c' },
    { id: 'h3-better-motion', strength: 0.6, trigger: 'b3tt3r' },
    { id: 'h3-vbvr-video-reasoning', strength: 0.8, trigger: 'vbvr' },
  ],
  prompt: 'she walks to the door',
  negativePrompt: 'blur, extra fingers',
  seed: 42,
  size: '768x1376',
  fps: 25,
  duration: 10,
  audio: 'off',
}

export const DEFAULT_RESULTS = [
  { id: 'clip-new', name: 'clip-new.mp4', mtime: 2, recipeMissing: false, recipe: SENT_RECIPE },
  { id: 'clip-old', name: 'clip-old.mp4', mtime: 1, recipeMissing: true, recipe: null },
]

export function expand(node) {
  if (node == null || node === false || node === true) {
    return node
  }
  if (typeof node === 'string' || typeof node === 'number') {
    return node
  }
  if (Array.isArray(node)) {
    return node.map(expand)
  }
  if (typeof node !== 'object') {
    return node
  }
  if (typeof node.type === 'function') {
    return expand(node.type(node.props || {}))
  }
  const props = node.props || {}
  const kids = Array.isArray(props.children) ? props.children.map(expand) : expand(props.children)
  return { type: node.type, props: { ...props, children: kids } }
}

export function walk(node, visit) {
  if (node == null || typeof node !== 'object') {
    return
  }
  if (Array.isArray(node)) {
    node.forEach(item => walk(item, visit))
    return
  }
  visit(node)
  walk(node.props && node.props.children, visit)
  // a ListRow carries its label and its action button as props, not children
  walk(node.props && node.props.action, visit)
}

export function findAll(node, pred) {
  const hit = []
  walk(node, item => {
    if (pred(item)) {
      hit.push(item)
    }
  })
  return hit
}

export function findTestId(node, id) {
  return findAll(node, item => item.props && item.props['data-testid'] === id)[0] || null
}

export function findScreen(node, id) {
  return findAll(node, item => item.props && item.props['data-sb-screen'] === id)[0] || null
}

export function textOf(node) {
  const bits = []
  walk(node, item => {
    const kids = item.props && item.props.children
    if (typeof kids === 'string' || typeof kids === 'number') {
      bits.push(String(kids))
    }
  })
  if (typeof node === 'string') {
    return node
  }
  return bits.join(' ')
}

export async function loadPlugin({
  recipes = [H3_MIX],
  quoteBody = { spark: SPARK_ONE },
  quoteWait = null,
  recipesFail = false,
  girl = 'probe',
  results = DEFAULT_RESULTS,
  sendBody = { ok: true, message: 'Scene card for probe.' },
  sessionId = 'sess-probe-1',
  composerSubmit = null,
  optionsBody = null,
  refineBody = null,
  castBody = null,
  saveBody = null,
  limitsBody = LIMITS_H3,
  faceBody = null,
  hostRequest = null,
  roster = null,
  profile = null,
  stylesBody = null,
  stylesFail = null,
  styleDetail = null,
} = {}) {
  const folder = mkdtempSync(join(tmpdir(), 'scene-builder-pane-'))
  const sdk = join(folder, 'sdk.mjs')
  writeFileSync(sdk, [
    'export const host = { navigate: path => globalThis.__sbNav.push(path), openSession: async (id, opts) => { globalThis.__sbNav.push(`session:${id}`); if (opts && opts.profile) { globalThis.__sbGirl = opts.profile; globalThis.__sbProfile = opts.profile; for (const fn of (globalThis.__sbOwnerListeners || [])) fn({ profile: opts.profile, route: "primary" }) } },',
    '  listPersistedSessions: async (_route, opts) => (globalThis.__sbListPersisted ? globalThis.__sbListPersisted(_route, opts) : { sessions: [], total: 0 }),',
    '  request: (method, params) => { globalThis.__sbRpc.push({ method, params }); if (globalThis.__sbHostRequest) return globalThis.__sbHostRequest(method, params); if (method === "plugins.manage") return Promise.resolve({ plugins: [{ key: "scene-builder", name: "scene-builder", status: "enabled" }] }); if (method === "config.get") return Promise.resolve({ config: { scene_builder: { recipes_root: "D:/recipes" } } }); return Promise.resolve({ id: "t_fake" }) },',
    '  newChat: async profile => { globalThis.__sbSwitched.push(profile); globalThis.__sbProfile = profile },',
    '  profiles: { list: async () => ({ profiles: Object.keys(globalThis.__sbRoster || {}).map(name => ({ name, display_name: name, path: "" })) }) },',
    '  requestProfile: async () => { throw new Error("requestProfile is a gateway call, not a config read") },',
    '  state: { profile: { get: () => globalThis.__sbProfile || null }, focusedSessionProfile: { get: () => globalThis.__sbGirl }, focusedSessionOwner: { get: () => (globalThis.__sbGirl ? { connectionId: "conn-sb", profile: globalThis.__sbGirl } : null), listen() { return () => {} }, subscribe() { return () => {} } }, focusedSessionId: { get: () => globalThis.__sbSessionId }, model: { get: () => globalThis.__sbModel || null } },',
    '  composer: { submit: (sessionId, text) => { globalThis.__sbComposer.push({ sessionId, text }); return globalThis.__sbComposerSubmit ? globalThis.__sbComposerSubmit(sessionId, text) : true } } }',
    'export const atom = value => ({ value, get() { return this.value }, set(v) { this.value = v }, listen() { return () => {} }, subscribe() { return () => {} } })',
    'export const useValue = a => a.get()',
    'export const cn = (...parts) => parts.filter(Boolean).join(" ")',
    'export const Button = (props) => ({ type: "Button", props })',
    'export const ListRow = (props) => ({ type: "ListRow", props })',
    'export const Badge = (props) => ({ type: "Badge", props })',
    'export const Tip = (props) => ({ type: "Tip", props })',
    'export const PANES_AREA = "panes"',
    'export const COMPOSER_AREAS = { actions: "composer.actions" }',
    'export const pluginSettingsHref = plugin => `/settings?plugin=${plugin}`',
    'function unquoteMedia(path) {',
    '  if (path.length < 2) return path',
    '  const a = path.charCodeAt(0)',
    '  const b = path.charCodeAt(path.length - 1)',
    '  if (a === b && (a === 34 || a === 39)) return path.slice(1, -1)',
    '  return path',
    '}',
    'export function MessageTextContent(props) {',
    '  const text = String((props && props.text) || "")',
    '  if (!text.startsWith("MEDIA:") || text.indexOf("file:") !== -1) {',
    '    return { type: "span", props: { children: text } }',
    '  }',
    '  const path = unquoteMedia(text.slice(6).trim())',
    '  const dot = path.lastIndexOf(".")',
    '  const ext = dot >= 0 ? path.slice(dot + 1).toLowerCase() : ""',
    '  const video = ext === "mp4" || ext === "webm" || ext === "mov" || ext === "mkv"',
    '  const image = ext === "png" || ext === "jpg" || ext === "jpeg" || ext === "webp"',
    '  if (!video && !image) return { type: "span", props: { children: text } }',
    '  const out = {',
    '    "data-media-renderer": "MessageTextContent",',
    '    "data-directive": text,',
    '    "data-path": path,',
    '    children: null,',
    '  }',
    '  if (video) out.controls = true',
    '  return { type: video ? "video" : "img", props: out }',
    '}',
    '',
  ].join('\n'))
  const react = join(folder, 'react.mjs')
  writeFileSync(react, 'export const useEffect = () => {}\n')
  const jsx = join(folder, 'jsx.mjs')
  writeFileSync(jsx, 'export const jsx = (type, props) => ({ type, props })\nexport const jsxs = jsx\n')
  globalThis.__sbNav = []
  globalThis.__sbOwnerListeners = []
  globalThis.__sbListPersisted = null
  globalThis.__sbGirl = girl
  globalThis.__sbRoster = roster
  globalThis.__sbProfile = profile
  globalThis.__sbSwitched = []
  globalThis.__sbSessionId = sessionId
  globalThis.__sbComposer = []
  globalThis.__sbComposerSubmit = composerSubmit
  globalThis.__sbRpc = []
  globalThis.__sbHostRequest = hostRequest
  globalThis.__sbModel = null
  const rewritten = readFileSync(PLUGIN, 'utf8')
    .replace("'@hermes/plugin-sdk'", `'${pathToFileURL(sdk).href}'`)
    .replace("'react/jsx-runtime'", `'${pathToFileURL(jsx).href}'`)
    .replace(/from 'react'/g, `from '${pathToFileURL(react).href}'`)
  const url = `data:text/javascript;base64,${Buffer.from(`${rewritten}\n// ${Math.random()}`, 'utf8').toString('base64')}`
  const plugin = (await import(url)).default
  rmSync(folder, { recursive: true, force: true })
  const calls = []
  const taken = []
  const contributions = []
  const ctx = {
    register: c => {
      contributions.push(c)
      return () => {}
    },
    registerMany: cs => {
      contributions.push(...cs)
      return () => {}
    },
    rest: async (path, opts = {}) => {
      calls.push({ path, method: opts.method || 'GET', body: opts.body })
      if (path === '/companions') return scopeFromRoster(globalThis.__sbRoster, globalThis.__sbProfile)
      if (path === '/recipes' || path.endsWith('/recipes')) {
        if ((opts.method || 'GET') === 'POST') {
          if (saveBody instanceof Error) {
            throw saveBody
          }
          return typeof saveBody === 'function' ? saveBody(opts.body) : (saveBody || { ...opts.body, savedAt: 'now' })
        }
        if (recipesFail) {
          throw new Error('plugin not installed on this profile')
        }
        return { recipes }
      }
      if (path === '/options' || path.endsWith('/options')) {
        if (optionsBody instanceof Error) {
          throw optionsBody
        }
        if (typeof optionsBody === 'function') {
          return optionsBody(opts)
        }
        if ((opts.method || 'GET') === 'POST') {
          const groups = (optionsBody && optionsBody.groups) || {}
          const list = [...(groups[opts.body.group] || []), opts.body.label]
          return { group: opts.body.group, label: opts.body.label, added: true, options: list }
        }
        return optionsBody || { ok: true }
      }
      if (path.startsWith('/limits') || path.includes('/limits?')) {
        if (limitsBody instanceof Error) {
          throw limitsBody
        }
        return typeof limitsBody === 'function' ? limitsBody(path) : limitsBody
      }
      if (path.includes('/cast/') && path.endsWith('/face')) {
        if (faceBody instanceof Error) {
          throw faceBody
        }
        return typeof faceBody === 'function' ? faceBody(path) : (faceBody || { media: 'image/png', base64: 'iVBORw0KGgo=' })
      }
      if (path === '/cast' || path.endsWith('/cast')) {
        if (castBody instanceof Error) {
          throw castBody
        }
        return castBody || { cast: [], reason: null }
      }
      if (path === '/swatches' || path.endsWith('/swatches')) {
        const err = new Error('no swatches yet')
        err.status = 404
        throw err
      }
      if (path === '/quote' || path.endsWith('/quote')) {
        if (quoteWait) {
          await quoteWait
        }
        return quoteBody
      }
      if (path === '/send' || path.endsWith('/send')) {
        return typeof sendBody === 'function' ? sendBody(opts.body) : sendBody
      }
      if (path === '/results' || path.endsWith('/results')) {
        return { results }
      }
      if (path === '/styles' || path.endsWith('/styles')) {
        if (stylesFail) {
          throw stylesFail
        }
        return stylesBody || {
          styles: [
            { id: 'his-style', name: 'His Style', status: 'saved', version: 1, look: 'his-mix', active: true },
            { id: 'soft-look', name: 'Soft look', status: 'draft', revision: 1, look: 'soft', active: false },
          ],
          activeStyle: 'his-style',
          off: null,
          error: null,
        }
      }
      if (path.endsWith('/styles/drafts') && opts.method === 'POST') {
        return {
          id: (opts.body && opts.body.id) || 'anime',
          name: (opts.body && opts.body.name) || 'Anime',
          revision: opts.body && opts.body.id ? 2 : 1,
          status: 'draft',
          saved: false,
          look: 'anime',
          diff: ['+ always: ' + ((opts.body && opts.body.notes) || ''), '~ look: his-mix → anime'],
        }
      }
      if (/\/styles\/[^/]+\/takes$/.test(path) && opts.method === 'POST') {
        const kind = opts.body && opts.body.kind
        const take = 1 + taken.reduce((max, row) => Math.max(max, row.take || 0), 0)
        taken.push({ take, kind })
        return {
          take,
          kind,
          sparkLine: kind === 'still' ? '12 premiumSpark' : 'not measured',
          again: Boolean(opts.body && opts.body.again),
          saved: false,
          cap: { cap: 2, off: 'force_media.style_test_cap is not set' },
        }
      }
      if (/\/styles\/[^/]+\/feedback$/.test(path) && opts.method === 'POST') {
        return { styleUnchanged: true, feedback: opts.body && opts.body.clips, revision: opts.body && opts.body.revision }
      }
      if (/\/styles\/[^/]+\/save$/.test(path) && opts.method === 'POST') {
        return { id: 'anime', version: 1, status: 'saved', saved: 'v1.json', fromRevision: opts.body && opts.body.fromRevision }
      }
      if (path === '/active-style' || path.endsWith('/active-style')) {
        return {
          activeStyle: opts.body && opts.body.id,
          off: opts.body && opts.body.id == null ? 'force_media.active_style is not set' : null,
        }
      }
      const styleOne = path.match(/\/styles\/([^/]+)$/)
      if (styleOne && (!opts.method || opts.method === 'GET')) {
        return styleDetail || {
          id: decodeURIComponent(styleOne[1]),
          active: true,
          current: {
            version: 1,
            name: 'His Style',
            always: [{ text: 'keep the jacket', source: 'action' }],
            avoid: ['hat'],
            refuseWords: ['bare'],
          },
          versions: [
            { version: 1, name: 'His Style', savedBy: 'gm', always: [{ text: 'keep the jacket' }], avoid: ['hat'], refuseWords: ['bare'] },
          ],
          drafts: [],
        }
      }
      if (/\/styles\/[^/]+\/versions$/.test(path) && opts.method === 'POST') {
        const next = opts.body && opts.body.fromVersion ? opts.body.fromVersion + 1 : 2
        return { id: 'his-style', version: next, saved: 'v' + next + '.json' }
      }
      if (path.endsWith('/refine/always')) {
        return { op: 'style_draft', id: 'his-style', revision: 2, status: 'draft', saved: false, line: opts.body && opts.body.line }
      }
      if (path.endsWith('/refine')) {
        if (refineBody instanceof Error) throw refineBody
        if (typeof refineBody === 'function') return refineBody(opts)
        return refineBody || {
          quoted: Boolean(opts.body && opts.body.kind === 'clip' && !opts.body.confirmed),
          wrote: Boolean(opts.body && (opts.body.confirmed || opts.body.kind !== 'clip')),
          kind: opts.body && opts.body.kind,
          receipt: opts.body && (opts.body.confirmed || opts.body.kind !== 'clip') ? 'refine-still.json' : null,
          quote: opts.body && opts.body.kind === 'clip'
            ? { spark: { total: 12, unit: 'premiumSpark', source: 'estimate' }, model: 'test-model', imageRef: 'still.png' }
            : null,
        }
      }
      if (path === '/library-kind' || path.endsWith('/library-kind')) {
        return globalThis.__sbLibraryKind || { libraryDir: '', fixture: false }
      }
      return { ok: true }
    },
  }
  plugin.register(ctx)
  await new Promise(resolve => setTimeout(resolve, 0))
  await new Promise(resolve => setTimeout(resolve, 0))
  await new Promise(resolve => setTimeout(resolve, 0))
  await new Promise(resolve => setTimeout(resolve, 0))
  const pane = contributions.find(c => c.area === 'panes')
  const composer = contributions.find(c => c.area === 'composer.actions')
  const actions = pane.render().props.actions
  return {
    actions,
    calls,
    contributions,
    pane,
    composer,
    composerCalls: globalThis.__sbComposer,
    rpcCalls: globalThis.__sbRpc,
    setGirl(name) {
      globalThis.__sbGirl = name
    },
    render() {
      return expand(pane.render())
    },
  }
}

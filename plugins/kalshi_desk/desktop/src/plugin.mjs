import { PANES_AREA, ROUTES_AREA, SIDEBAR_NAV_AREA, host } from '@hermes/plugin-sdk'
import { h } from './jsx.mjs'
import { PANE_ID, PLUGIN_ID } from './pane.mjs'
import { widgetList } from './registry.mjs'
import { createDesk } from './store.mjs'
import { DeskPage, DeskPane } from './canvas.mjs'
import { bindCup, createCup } from './cup.mjs'

export const PAGE_PATH = '/kalshi'

// ctx.rest is the host door to /api/plugins/<id> (contrib/plugin.ts). A relative
// fetch never reaches the gateway inside the packaged Desktop. host.request is
// gateway JSON-RPC, not this plugin's HTTP routes.
function restPath(path) {
  return path.startsWith('/') ? path : `/${path}`
}

function hostRest(ctx, path, opts) {
  if (!ctx || typeof ctx.rest !== 'function') {
    throw new Error('kalshi desk has no host REST door (ctx.rest); a relative fetch does not reach the gateway')
  }
  return opts ? ctx.rest(restPath(path), opts) : ctx.rest(restPath(path))
}

// One store for the right-dock pane and the /kalshi page. Its timers run while either is on screen: the host's
// visibility atom says when the pane is the visible tab, and a mounted page counts itself in. The layout is kept
// through ctx.storage (localStorage, scoped to this plugin by the host).
export function mount(ctx, hooks) {
  const hostApi = hooks.host || host
  let pageViews = 0
  const visible = () => hooks.visible() || pageViews > 0
  const desk = createDesk({
    rest: (path, opts) => hostRest(ctx, path, opts),
    load: hooks.load,
    visible,
    schedule: hooks.schedule,
    clear: hooks.clear,
    now: hooks.now || (() => Date.now()),
    later: hooks.later,
    cancel: hooks.cancel,
    storage: ctx && ctx.storage && typeof ctx.storage.get === 'function' && typeof ctx.storage.set === 'function' ? ctx.storage : null,
    widgets: widgetList(),
  })
  // the Contest widget reads the cup's own routes through the same door, only while it is mounted and on screen
  const cup = bindCup(desk, createCup({
    rest: (path, opts) => hostRest(ctx, path, opts),
    visible,
    schedule: hooks.schedule,
    clear: hooks.clear,
    now: hooks.now || (() => Date.now()),
  }))
  const follow = () => {
    if (visible()) desk.arm()
    else desk.stop()
    cup.follow()
  }
  const paneId = `${PLUGIN_ID}:${PANE_ID}`
  let unsubscribe = null
  if (hostApi && typeof hostApi.paneVisibility === 'function') {
    const atom = hostApi.paneVisibility(paneId)
    if (atom && typeof atom.subscribe === 'function') {
      const off = atom.subscribe(follow)
      unsubscribe = typeof off === 'function' ? off : null
    }
  }
  // the page counts itself on screen while mounted; leaving it stops the timers unless the pane is still shown
  const pageView = () => {
    pageViews += 1
    follow()
    return () => {
      pageViews -= 1
      follow()
    }
  }
  const navigate = hostApi && typeof hostApi.navigate === 'function' ? path => hostApi.navigate(path) : null
  const openPage = navigate ? () => navigate(PAGE_PATH) : null
  ctx.registerMany([
    {
      id: PANE_ID,
      area: PANES_AREA,
      title: 'Kalshi desk',
      data: { placement: 'right', collapsible: true, dock: { pane: 'workspace', pos: 'right' }, width: '380px', minWidth: '320px' },
      render: () => h(DeskPane, { store: desk, onOpenPage: openPage }),
    },
    { id: 'page', area: ROUTES_AREA, title: 'Kalshi desk', data: { path: PAGE_PATH }, render: () => h(DeskPage, { store: desk, onView: pageView }) },
    { id: 'desk-nav', area: SIDEBAR_NAV_AREA, data: { path: PAGE_PATH, label: 'Kalshi desk', codicon: 'graph-line' } },
  ])
  if (ctx && typeof ctx.onDispose === 'function') {
    ctx.onDispose(() => {
      if (unsubscribe) unsubscribe()
      desk.dispose()
      cup.dispose()
    })
  }
  if (visible()) desk.arm()
  return { refresh: desk.refresh, poll: desk.poll, liveTick: desk.liveTick, loadMarkets: desk.loadMarkets, store: desk, paneId, pageView }
}

export default {
  id: PLUGIN_ID,
  name: 'Kalshi desk',
  description: 'Kalshi markets every second, priced from the order book; a local paper book with opening limits and the contest; and, on the owner\'s desk, a connected Kalshi account that sends live orders within its caps once armed.',
  register(ctx) {
    const visibleAtom = host && typeof host.paneVisibility === 'function'
      ? host.paneVisibility(`${PLUGIN_ID}:${PANE_ID}`)
      : null
    return mount(ctx, {
      host,
      visible: () => (visibleAtom ? visibleAtom.get() : true),
      load: () => hostRest(ctx, '/snapshot'),
      schedule: (fn, ms) => setInterval(fn, ms),
      clear: (id) => clearInterval(id),
      later: (fn, ms) => setTimeout(fn, ms),
      cancel: (id) => clearTimeout(id),
      now: () => Date.now(),
    })
  },
}

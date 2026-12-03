// The desk as a page of the web dashboard (the one the owner opens on his phone). The dashboard loads this bundle as a
// classic <script> and hands it window.__HERMES_PLUGIN_SDK__ (React, fetchJSON) and window.__HERMES_PLUGINS__.register
// (web/src/plugins/registry.ts). The widgets get the same store they get in Desktop; only the host doors differ:
// - rest: SDK.fetchJSON on /api/plugins/kalshi_desk/<path>, the dashboard's own auth (session-token header on loopback,
//   the sign-in cookie behind the password gate) and its 401 → sign-in redirect;
// - storage: localStorage under hermes.plugin.kalshi_desk.<key>, the keys Desktop's ctx.storage uses;
// - visibility: the page counts as on screen while it is mounted AND the tab is visible, so a phone with the page in
//   the background or the screen off reads nothing.
import { useEffect, useState } from 'react'
import { h } from './jsx.mjs'
import { PLUGIN_ID } from './pane.mjs'
import { widgetList } from './registry.mjs'
import { createDesk } from './store.mjs'
import { bindCup, createCup } from './cup.mjs'
import { useDesk } from './ui.mjs'
import { Desk } from './canvas.mjs'
import { PHONE_QUERY, PhoneDesk } from './phone.mjs'

export function dashboardRest(fetchJSON, pluginId = PLUGIN_ID) {
  return async (path, opts) => {
    const suffix = path.startsWith('/') ? path : `/${path}`
    // the namespace is the boundary, as in Desktop's pluginRest: no segment may climb out of it
    if (suffix.split(/[?#]/, 1)[0].split('/').includes('..')) throw new Error(`kalshi desk: illegal path traversal in "${path}"`)
    const url = `/api/plugins/${pluginId}${suffix}`
    if (!opts) return fetchJSON(url)
    const init = { method: opts.method || 'GET' }
    if (opts.body !== undefined) {
      init.headers = { 'Content-Type': 'application/json' }
      init.body = JSON.stringify(opts.body)
    }
    return fetchJSON(url, init)
  }
}

export function dashboardStorage(win, pluginId = PLUGIN_ID) {
  const scoped = key => `hermes.plugin.${pluginId}.${key}`
  return {
    get(key, fallback) {
      let raw = null
      try {
        raw = win.localStorage.getItem(scoped(key))
      } catch {
        return fallback
      }
      if (raw === null) return fallback
      try {
        return JSON.parse(raw)
      } catch {
        return fallback
      }
    },
    set(key, value) {
      win.localStorage.setItem(scoped(key), JSON.stringify(value))
    },
  }
}

function usePhone(win) {
  const [phone, setPhone] = useState(() => win.matchMedia(PHONE_QUERY).matches)
  useEffect(() => {
    const query = win.matchMedia(PHONE_QUERY)
    const follow = () => setPhone(query.matches)
    follow()
    query.addEventListener('change', follow)
    return () => query.removeEventListener('change', follow)
  }, [win])
  return phone
}

export function mountDashboard({ rest, storage, win, now = () => Date.now() }) {
  let views = 0
  const visible = () => views > 0 && win.document.visibilityState === 'visible'
  const desk = createDesk({
    rest,
    load: () => rest('/snapshot'),
    visible,
    schedule: (fn, ms) => win.setInterval(fn, ms),
    clear: id => win.clearInterval(id),
    later: (fn, ms) => win.setTimeout(fn, ms),
    cancel: id => win.clearTimeout(id),
    now,
    storage,
    widgets: widgetList(),
  })
  // the Contest widget's own source, on the same door and the same rule: read only while it is mounted and on screen
  const cup = bindCup(desk, createCup({
    rest,
    visible,
    schedule: (fn, ms) => win.setInterval(fn, ms),
    clear: id => win.clearInterval(id),
    now,
  }))
  const follow = () => {
    if (visible()) desk.arm()
    else desk.stop()
    cup.follow()
  }
  win.document.addEventListener('visibilitychange', follow)
  const onView = () => {
    views += 1
    follow()
    return () => {
      views -= 1
      follow()
    }
  }
  function DashboardPage() {
    const state = useDesk(desk)
    const phone = usePhone(win)
    useEffect(onView, [])
    return h('div', { className: `kd-dash${phone ? ' kd-phone' : ''}`, 'data-layout': phone ? 'phone' : 'wide' },
      phone ? h(PhoneDesk, { state, store: desk, storage }) : h(Desk, { state, store: desk, where: 'page' }))
  }
  return { store: desk, Page: DashboardPage, onView }
}

export function registerDashboard(win) {
  const sdk = win.__HERMES_PLUGIN_SDK__
  const plugins = win.__HERMES_PLUGINS__
  if (!sdk || typeof sdk.fetchJSON !== 'function' || !plugins || typeof plugins.register !== 'function') {
    throw new Error('kalshi desk: this dashboard gives plugins no __HERMES_PLUGIN_SDK__.fetchJSON or __HERMES_PLUGINS__.register')
  }
  const mounted = mountDashboard({ rest: dashboardRest(sdk.fetchJSON), storage: dashboardStorage(win), win })
  plugins.register(PLUGIN_ID, mounted.Page)
  return mounted
}

registerDashboard(window)

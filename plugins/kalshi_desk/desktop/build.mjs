// Hermes loads one file per host. Concatenate src, in ORDER, into two bundles from the SAME sources. Node only.
// node build.mjs            writes desktop/plugin.js, dashboard/dist/index.js and dashboard/dist/style.css
// node build.mjs --check    exits 1 when any committed file differs from a fresh build
// Every file shares one scope in a bundle: top-level names must be unique across files, imports stay on one line,
// and registry.mjs comes before any widget file because each widget registers itself when it loads.
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { DASHBOARD_CSS, phoneTextFloor } from './src/dashboard-css.mjs'
import { CANVAS_CSS } from './src/canvas-css.mjs'
import { CONTEST_CSS } from './src/contest-css.mjs'
import { DESK_CSS } from './src/desk-theme.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
// desk-theme.mjs is the shared desk stylesheet, carried here byte for byte from the bundle: the fork has no
// plugins/desktop_shared, and a plugins/ folder without a plugin would sit in the plugin loader's scan.
const ORDER = [
  'desk-theme.mjs', 'pane.mjs', 'format.mjs', 'jsx.mjs', 'ui.mjs', 'paper-ui.mjs', 'registry.mjs', 'layout.mjs', 'said.mjs', 'store.mjs', 'portfolio-model.mjs', 'canvas-css.mjs', 'contest-css.mjs', 'cup.mjs',
  'widgets/market.mjs', 'widgets/orderbook.mjs', 'widgets/review.mjs', 'widgets/watchlist.mjs', 'widgets/ticket.mjs', 'widgets/portfolio.mjs',
  'widgets/research.mjs', 'widgets/opening.mjs', 'widgets/realticket.mjs', 'widgets/contest.mjs', 'widgets/account.mjs',
  'topbar.mjs', 'canvas.mjs', 'plugin.mjs',
]
const ALLOWED = ['@hermes/plugin-sdk', 'react', 'react/jsx-runtime']

// The web dashboard runs a plugin as a classic <script> (web/src/plugins/usePlugins.ts), not a module: the same files,
// with dashboard-entry.mjs in place of Desktop's plugin.mjs, go into one function that takes React from
// window.__HERMES_PLUGIN_SDK__. A widget added to ORDER lands in both bundles.
const DASHBOARD_ORDER = [...ORDER.filter(name => name !== 'plugin.mjs'), 'phone.mjs', 'dashboard-entry.mjs']
const DASHBOARD_ALLOWED = ['react', 'react/jsx-runtime']

const lf = text => text.replace(/\r\n/g, '\n')

function gather(order, allowed, { keepDefault }) {
  const external = new Map()
  const bodies = []
  for (const name of order) {
    const text = lf(readFileSync(join(HERE, 'src', name), 'utf8'))
    const lines = []
    for (const line of text.split('\n')) {
      const found = line.match(/^import\s+(.+?)\s+from\s+'([^']+)'\s*$/)
      if (found) {
        const [, names, spec] = found
        if (spec.startsWith('.')) continue
        if (!allowed.includes(spec)) throw new Error(`${name}: import of ${spec} is not allowed`)
        const set = external.get(spec) ?? new Set()
        names.replace(/[{}]/g, '').split(',').map(part => part.trim()).filter(Boolean).forEach(part => set.add(part))
        external.set(spec, set)
        continue
      }
      if (/^export\s+default\b/.test(line)) {
        if (!keepDefault) throw new Error(`${name}: a dashboard bundle has no default export`)
        lines.push(line)
        continue
      }
      lines.push(line.replace(/^export\s+(const|let|function|class)\b/, '$1'))
    }
    bodies.push(`// ---- ${name} ----\n${lines.join('\n').trim()}\n`)
  }
  return { external, bodies }
}

function desktopBundle() {
  const { external, bodies } = gather(ORDER, ALLOWED, { keepDefault: true })
  const imports = [...external.entries()].map(([spec, names]) => `import { ${[...names].join(', ')} } from '${spec}'`)
  return `${imports.join('\n')}\n\n${bodies.join('\n')}`
}

// React's automatic runtime on React.createElement: children leave props and go in as arguments (jsxs: a static list,
// one argument each), the key as the config's key.
const JSX_SHIM = `function jsx(type, props, key) {
  const { children, ...rest } = props
  if (key !== undefined) rest.key = key
  return children === undefined ? React.createElement(type, rest) : React.createElement(type, rest, children)
}
function jsxs(type, props, key) {
  const { children, ...rest } = props
  if (key !== undefined) rest.key = key
  return React.createElement(type, rest, ...children)
}`

function dashboardBundle() {
  const { external, bodies } = gather(DASHBOARD_ORDER, DASHBOARD_ALLOWED, { keepDefault: false })
  const jsxNames = [...(external.get('react/jsx-runtime') ?? [])]
  const unknown = jsxNames.filter(name => name !== 'jsx' && name !== 'jsxs')
  if (unknown.length) throw new Error(`react/jsx-runtime: only jsx and jsxs are carried, not ${unknown.join(', ')}`)
  const hooks = [...(external.get('react') ?? [])]
  const head = [
    '// Kalshi desk, web dashboard page. Built by plugins/kalshi_desk/desktop/build.mjs from desktop/src; do not edit.',
    '(function () {',
    "'use strict'",
    'const SDK = window.__HERMES_PLUGIN_SDK__',
    "if (!SDK || !SDK.React) throw new Error('kalshi desk: this dashboard gives plugins no __HERMES_PLUGIN_SDK__.React')",
    'const React = SDK.React',
    hooks.length ? `const { ${hooks.join(', ')} } = React` : '',
    jsxNames.length ? JSX_SHIM : '',
  ].filter(Boolean)
  return `${head.join('\n')}\n\n${bodies.join('\n')}})()\n`
}

// The floor first: the dashboard's own phone sizes (16 px inputs, the move arrows) come later and win at equal weight.
function dashboardStyle() {
  return `/* Kalshi desk, web dashboard page. Built by plugins/kalshi_desk/desktop/build.mjs; do not edit. */\n${phoneTextFloor(DESK_CSS + CANVAS_CSS + CONTEST_CSS)}${DASHBOARD_CSS}`
}

const DASHBOARD_DIST = join(HERE, '..', 'dashboard', 'dist')
const outputs = [
  ['desktop/plugin.js', join(HERE, 'plugin.js'), desktopBundle()],
  ['dashboard/dist/index.js', join(DASHBOARD_DIST, 'index.js'), dashboardBundle()],
  ['dashboard/dist/style.css', join(DASHBOARD_DIST, 'style.css'), dashboardStyle()],
]

if (process.argv.includes('--check')) {
  const stale = outputs.filter(([, target, out]) => {
    try {
      return lf(readFileSync(target, 'utf8')) !== out
    } catch {
      return true
    }
  })
  if (stale.length) {
    console.error(`${stale.map(([label]) => label).join(', ')} stale: run node build.mjs`)
    process.exit(1)
  }
  console.log(`${outputs.map(([label]) => label).join(', ')} current`)
} else {
  for (const [label, target, out] of outputs) {
    writeFileSync(target, out)
    console.log(`wrote ${label} (${out.length} bytes)`)
  }
}

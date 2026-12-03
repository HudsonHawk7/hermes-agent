// Hermes loads a runtime plugin as ONE file through a blob import that refuses every relative import
// (apps/desktop/src/contrib/runtime-loader.ts:333-359, 367-420), so the sources under src/ are concatenated
// into plugin.js here. Zero dependencies: node only. Run from this folder: node build.mjs
// (node build.mjs --check compares the committed plugin.js with a fresh build and exits 1 when it differs.)
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
export const ORDER = ['words.mjs', 'media.mjs', 'camera.mjs', 'dwell.mjs', 'look.mjs', 'queue.mjs', 'layout.mjs', 'state.mjs', 'strip.mjs', 'settings.mjs', 'popup.mjs', 'popup-view.mjs', 'chips.mjs', 'graph.mjs', 'moves.mjs', 'lipsync.mjs', 'packs.mjs', 'review-panel.mjs', 'review-view.mjs', 'plugin.mjs']
const ALLOWED = ['@hermes/plugin-sdk', 'react', 'react/jsx-runtime']

// Line endings are normalised on the way in and compared normalised on the way out, so a checkout that turned
// LF into CRLF (git autocrlf) still builds the same bundle and still passes the freshness check.
export const lf = text => text.replace(/\r\n/g, '\n')

export function bundle(sources) {
  const external = new Map()
  const bodies = []
  for (const [name, raw] of sources) {
    const text = lf(raw)
    const lines = []
    for (const line of text.split('\n')) {
      const importMatch = line.match(/^import\s+(.+?)\s+from\s+'([^']+)'\s*$/)
      if (importMatch) {
        const [, names, spec] = importMatch
        if (spec.startsWith('.')) {
          continue
        }
        if (!ALLOWED.includes(spec)) {
          throw new Error(`${name}: import of ${spec} is not allowed in a runtime plugin`)
        }
        const set = external.get(spec) ?? new Set()
        names.replace(/[{}]/g, '').split(',').map(part => part.trim()).filter(Boolean).forEach(n => set.add(n))
        external.set(spec, set)
        continue
      }
      if (/^export\s+default\b/.test(line)) {
        lines.push(line)
        continue
      }
      lines.push(line.replace(/^export\s+((?:async\s+)?(?:const|let|function|class)\b)/, '$1'))
    }
    bodies.push(`// ---- ${name} ----\n${lines.join('\n').trim()}\n`)
  }
  const header = [...external.entries()]
    .map(([spec, names]) => `import { ${[...names].sort().join(', ')} } from '${spec}'`)
    .join('\n')
  return `// Built by build.mjs from src/ — do not edit; edit src/*.mjs and rebuild.\n${header}\n\n${bodies.join('\n')}`
}

export function build() {
  const shared = readFileSync(join(HERE, '..', '..', 'desktop_shared', 'companion-chooser.mjs'), 'utf8')
  const sources = [['companion-chooser.mjs', shared], ...ORDER.map(name => [name, readFileSync(join(HERE, 'src', name), 'utf8')])]
  return bundle(sources)
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const fresh = build()
  const target = join(HERE, 'plugin.js')
  if (process.argv.includes('--check')) {
    const committed = lf(readFileSync(target, 'utf8'))
    if (committed !== fresh) {
      console.error('plugin.js is stale: run node build.mjs')
      process.exit(1)
    }
    console.log('plugin.js is current')
  } else {
    writeFileSync(target, fresh)
    console.log(`wrote ${target} (${fresh.length} bytes)`)
  }
}

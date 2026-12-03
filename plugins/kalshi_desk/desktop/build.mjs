// Hermes loads one file. Concatenate the shared desk theme and src into plugin.js. Node only.
// node build.mjs            writes plugin.js
// node build.mjs --check    exits 1 when the committed plugin.js differs from a fresh build
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const SHARED = [['desk-theme.mjs', join(HERE, '..', '..', 'desktop_shared', 'desk-theme.mjs')]]
const ORDER = ['pane.mjs', 'format.mjs', 'jsx.mjs', 'plugin.mjs']
const ALLOWED = ['@hermes/plugin-sdk', 'react', 'react/jsx-runtime']

const lf = text => text.replace(/\r\n/g, '\n')

function bundle() {
  const external = new Map()
  const bodies = []
  const sources = [...SHARED, ...ORDER.map(name => [name, join(HERE, 'src', name)])]
  for (const [name, file] of sources) {
    const text = lf(readFileSync(file, 'utf8'))
    const lines = []
    for (const line of text.split('\n')) {
      const found = line.match(/^import\s+(.+?)\s+from\s+'([^']+)'\s*$/)
      if (found) {
        const [, names, spec] = found
        if (spec.startsWith('.')) continue
        if (!ALLOWED.includes(spec)) throw new Error(`${name}: import of ${spec} is not allowed`)
        const set = external.get(spec) ?? new Set()
        names.replace(/[{}]/g, '').split(',').map(part => part.trim()).filter(Boolean).forEach(part => set.add(part))
        external.set(spec, set)
        continue
      }
      if (/^export\s+default\b/.test(line)) {
        lines.push(line)
        continue
      }
      lines.push(line.replace(/^export\s+(const|let|function|class)\b/, '$1'))
    }
    bodies.push(`// ---- ${name} ----\n${lines.join('\n').trim()}\n`)
  }
  const imports = [...external.entries()].map(([spec, names]) => `import { ${[...names].join(', ')} } from '${spec}'`)
  return `${imports.join('\n')}\n\n${bodies.join('\n')}`
}

const out = bundle()
const target = join(HERE, 'plugin.js')
if (process.argv.includes('--check')) {
  if (lf(readFileSync(target, 'utf8')) !== out) {
    console.error('plugin.js is stale: run node build.mjs')
    process.exit(1)
  }
  console.log('plugin.js is current')
} else {
  writeFileSync(target, out)
  console.log(`wrote plugin.js (${out.length} bytes)`)
}

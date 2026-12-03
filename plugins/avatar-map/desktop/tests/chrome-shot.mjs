import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const chrome = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
const out = process.argv[2]
const screens = process.argv.length > 3
  ? process.argv.slice(3)
  : ['look-open', 'look-disabled', 'look-pick']
if (!out) {
  console.error('usage: node chrome-shot.mjs <dir> [screen ...]')
  process.exit(2)
}
let failed = 0
for (const id of screens) {
  const html = join(out, `${id}.html`)
  const png = join(out, `${id}.png`)
  if (!existsSync(html)) {
    console.error(`missing ${html}`)
    failed += 1
    continue
  }
  const done = spawnSync(chrome, [
    '--headless=new',
    '--disable-gpu',
    '--hide-scrollbars',
    '--no-first-run',
    '--force-device-scale-factor=1',
    '--window-size=800,640',
    `--screenshot=${png}`,
    pathToFileURL(html).href,
  ], { encoding: 'utf8', timeout: 30000, windowsHide: true })
  if (done.status !== 0 || !existsSync(png)) {
    console.error(`${id}: chrome status ${done.status}\n${done.stderr || ''}\n${done.stdout || ''}`)
    failed += 1
  } else {
    console.log(`wrote ${png}`)
  }
}
process.exit(failed ? 1 : 0)

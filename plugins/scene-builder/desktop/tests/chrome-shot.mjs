import { spawnSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

function windowHeight(html) {
  const hit = readFileSync(html, 'utf8').match(/name="sb-shot-height" content="(\d+)"/)
  const n = hit ? Number(hit[1]) : 720
  return Number.isInteger(n) && n >= 720 && n <= 1600 ? n : 720
}

const chrome = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
const out = process.argv[2]
const screens = process.argv.length > 3
  ? process.argv.slice(3)
  : ['quick', 'finetune', 'recipes', 'parts', 'notsetup', 'send', 'results']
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
    `--window-size=360,${windowHeight(html)}`,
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

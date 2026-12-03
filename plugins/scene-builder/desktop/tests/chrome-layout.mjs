import { spawnSync } from 'node:child_process'
import { mkdirSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

export const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe'

export function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[ch]))
}

export function toHtml(node) {
  if (node == null || node === false || node === true) {
    return ''
  }
  if (typeof node === 'string' || typeof node === 'number') {
    return escapeHtml(node)
  }
  if (Array.isArray(node)) {
    return node.map(toHtml).join('')
  }
  const props = node.props || {}
  const tag = typeof node.type === 'string' ? node.type : 'div'
  if (tag === 'style') {
    return `<style>${typeof props.children === 'string' ? props.children : ''}</style>`
  }
  if (tag === 'Button') {
    return `<button type="button"${props.disabled ? ' disabled' : ''}>${escapeHtml(props.label || '')}</button>`
  }
  if (tag === 'Badge') {
    return `<span class="sb-badge">${escapeHtml(props.label || '')}</span>`
  }
  const attrs = Object.entries(props)
    .filter(([key, value]) => key !== 'children' && !key.startsWith('on') && value != null && value !== false)
    .map(([key, value]) => {
      const name = key === 'className' ? 'class' : key
      if (value === true) {
        return ` ${name}`
      }
      return ` ${name}="${escapeHtml(value)}"`
    })
    .join('')
  return `<${tag}${attrs}>${toHtml(props.children)}</${tag}>`
}

export function measurePane(innerHtml, { width, height = 720 } = {}) {
  const dir = join(tmpdir(), 'scene-builder-layout')
  mkdirSync(dir, { recursive: true })
  const page = `<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=${width}">
<style>html,body{margin:0;padding:0;background:#0e0c0a}</style></head>
<body>
<div id="sb-pane" style="width:${width}px;height:${height}px;overflow:hidden;position:relative">${innerHtml}</div>
<pre id="sb-layout-report" hidden></pre>
<script>
(function () {
  const pane = document.getElementById('sb-pane');
  const box = pane.getBoundingClientRect();
  function textRects(el) {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const out = [];
    let n;
    while ((n = walker.nextNode())) {
      if (!String(n.nodeValue || '').trim()) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      out.push.apply(out, range.getClientRects());
    }
    return out.filter(function (x) { return x.width > 0 && x.height > 0; });
  }
  function info(el) {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const cx = r.left + Math.max(1, r.width / 2);
    const cy = r.top + Math.max(1, r.height / 2);
    const hit = document.elementFromPoint(cx, cy);
    const inside = r.width > 0 && r.height > 0
      && r.left >= box.left - 1 && r.right <= box.right + 1
      && r.top >= box.top - 1 && r.bottom <= box.bottom + 1;
    const clickable = !!(hit && (el === hit || el.contains(hit)));
    const rects = textRects(el);
    const overflowing = el.scrollWidth > el.clientWidth + 1;
    const labelInside = rects.length > 0 && rects.every(function (x) {
      return x.left >= box.left - 1 && x.right <= box.right + 1
        && x.top >= box.top - 1 && x.bottom <= box.bottom + 1;
    });
    return {
      text: (el.innerText || '').replace(/\\s+/g, ' ').trim(),
      left: Math.round(r.left),
      right: Math.round(r.right),
      top: Math.round(r.top),
      bottom: Math.round(r.bottom),
      width: Math.round(r.width),
      height: Math.round(r.height),
      lines: rects.length,
      overflowing: overflowing,
      labelInside: labelInside,
      inside: inside,
      clickable: clickable,
    };
  }
  const tabs = [...document.querySelectorAll('[data-sb-tab]')].map(el => Object.assign({
    id: el.getAttribute('data-sb-tab'),
  }, info(el)));
  const looks = [...document.querySelectorAll('[data-look]')].map(el => Object.assign({
    id: el.getAttribute('data-look'),
  }, info(el)));
  const styles = [...document.querySelectorAll('[data-style], [data-testid="sb-new-style"]')].map(el => Object.assign({
    id: el.getAttribute('data-style') || 'new',
    status: el.getAttribute('data-status') || 'new',
  }, info(el)));
  document.getElementById('sb-layout-report').textContent = JSON.stringify({
    width: Math.round(box.width),
    height: Math.round(box.height),
    tabs: tabs,
    looks: looks,
    styles: styles,
  });
})();
</script>
</body></html>`
  const file = join(dir, `pane-${width}.html`)
  writeFileSync(file, page)
  const done = spawnSync(CHROME, [
    '--headless=new',
    '--disable-gpu',
    '--hide-scrollbars',
    '--no-first-run',
    '--force-device-scale-factor=1',
    `--window-size=${width},${height}`,
    '--virtual-time-budget=5000',
    '--dump-dom',
    pathToFileURL(file).href,
  ], { encoding: 'utf8', timeout: 30000, windowsHide: true, maxBuffer: 12 * 1024 * 1024 })
  if (done.status !== 0) {
    throw new Error(`chrome status ${done.status}\n${done.stderr || ''}\n${(done.stdout || '').slice(0, 800)}`)
  }
  const stdout = done.stdout || ''
  const match = stdout.match(/id="sb-layout-report"[^>]*>([^<]*)<\/pre>/)
    || stdout.match(/id="sb-layout-report"[^>]*>([\s\S]*?)<\/pre>/)
  if (!match) {
    throw new Error(`no sb-layout-report in dump-dom (${stdout.length} chars)`)
  }
  const raw = match[1]
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&')
    .trim()
  return JSON.parse(raw)
}

// The dashboard page's stylesheet (dashboard/dist/style.css, which the dashboard links in its <head>). build.mjs writes
// it; it is not part of either bundle. Two jobs:
// 1. The desk is drawn on Desktop's --ui-* tokens, which the web dashboard does not define. `.kd-dash` defines them
//    from the dashboard theme's own --midground-base / --background-base, so the desk follows the dashboard's theme.
// 2. The phone layout (`.kd-phone`, set under PHONE_MAX_PX): the top bar in two rows (mode switch and the LIVE chip
//    first), 44 px touch targets, wide tables scrolling in their own box with the first column pinned, 16 px fields
//    (inputs, selects and the Account's public-key box: a phone browser zooms the page into a smaller field), and,
//    from phoneTextFloor, no text under 14 px. The
//    Portfolio's summary is two tiles a row and its tabs scroll sideways; a grid of order tables gets a 0 minimum
//    so a wide table scrolls in its box instead of widening the page. The Contest's tables, which turn into
//    stacked cards in a narrow container, stay tables on the phone under the same rule as every other table.

export const PHONE_TEXT_PX = 14
export const TOUCH_PX = 44

const INK = 'var(--midground-base,#ffe6cb)'
const GROUND = 'var(--background-base,#041c1c)'
const mix = (share, other = GROUND) => `color-mix(in srgb,${INK} ${share}%,${other})`

export const DASHBOARD_CSS = `
.kd-dash{--ui-text-primary:${INK};--ui-text-secondary:${mix(80)};--ui-text-tertiary:${mix(70)};--ui-text-quaternary:${mix(62)};--ui-bg-editor:${GROUND};--ui-bg-card:${mix(4)};--ui-bg-elevated:${mix(8)};--ui-bg-tertiary:${mix(12)};--ui-stroke-secondary:${mix(18, 'transparent')};--ui-control-hover-background:${mix(10, 'transparent')};--ui-row-hover-background:${mix(6, 'transparent')};--ui-cyan:#22d3ee;--ui-green:#4ade80;--ui-red:#fb2c36;--ui-yellow:#ffbd38;color:var(--ui-text-primary)}
.kd-dash .fdesk{height:auto;overflow:visible;scrollbar-gutter:auto}
.kd-dash .kd-page .kd-top{padding-left:12px;padding-right:12px}
.kd-phone .kd-top{gap:8px;padding:8px 10px 6px}
.kd-phone .kd-top::before{content:"";order:1;flex:0 0 100%;height:0}
.kd-phone .kd-top > *{order:2}
.kd-phone .kd-top > .kd-mode,.kd-phone .kd-top > .kd-live{order:0}
.kd-phone .kd-spacer{display:none}
.kd-phone .kd-live{white-space:normal;flex-wrap:wrap;row-gap:2px}
.kd-phone .kd-mode{flex-wrap:wrap}
.kd-phone .kd-mode-opt{padding:0 16px}
.kd-phone .kd-bar{padding:8px 0}
.kd-phone .kd-menu{margin:0 0 8px}
.kd-phone .kd-stage{padding:0 0 14px}
.kd-phone .kd-pw-head{flex-wrap:wrap;padding:2px 2px 2px 12px}
.kd-phone .kd-w-head h2{white-space:normal;overflow:visible;font-size:16px}
.kd-pw-tools{display:inline-flex;gap:2px;margin-left:auto}
.kd-phone .kd-pw-tools .kd-wbtn{font-size:18px}
.kd-phone .kd-wbtn:disabled{opacity:.4}
.kd-phone button,.kd-phone input,.kd-phone select,.kd-phone summary{min-height:${TOUCH_PX}px}
.kd-phone button{min-width:${TOUCH_PX}px}
.kd-phone summary{padding:12px 0}
.kd-phone .kd-link,.kd-phone .kd-open-market{display:inline-flex;align-items:center}
.kd-phone .kd-open-market{flex-direction:column;align-items:flex-start;justify-content:center}
.kd-phone .kd.fdesk input,.kd-phone .kd.fdesk select,.kd-phone .kd.fdesk textarea{font-size:16px}
.kd-phone .fdesk-table-wrap{overflow-x:auto;max-width:100%}
.kd-phone .fdesk-table th:first-child,.kd-phone .fdesk-table td:first-child{position:sticky;left:0;z-index:1;background:var(--ui-bg-card)}
.kd-phone svg text{font-size:${PHONE_TEXT_PX}px}
.kd-phone [title]:not(button):not(input):not(select){text-decoration:underline dotted;text-underline-offset:3px}
.kd-phone .kd .kd-pf-summary{grid-template-columns:repeat(2,minmax(0,1fr))}
.kd-phone .kd-book-tabs{flex:1 1 100%;min-width:0;flex-wrap:nowrap;overflow-x:auto}
.kd-phone .kd-book-tabs button{flex:0 0 auto;white-space:nowrap}
.kd-phone .kd-order-groups{grid-template-columns:minmax(0,1fr)}
.kd-phone .kd-order-group{min-width:0}
.kd-phone .kd-rail-row{min-height:${TOUCH_PX}px}
.kd-phone .kd-cup-wrap{overflow-x:auto;max-width:100%}
.kd-phone .kd-cup-table{width:max-content;min-width:100%}
.kd-phone .kd-cup-table thead tr,.kd-phone .kd-cup-table tbody tr{display:table-row}
.kd-phone .kd-cup-table thead th,.kd-phone .kd-cup-table tbody td{padding:5px 8px;border-bottom:1px solid var(--ui-stroke-secondary)}
.kd-phone .kd-cup-table tbody td[data-label]::before{content:none}
.kd-phone .kd-cup-table th:first-child,.kd-phone .kd-cup-table td:first-child{position:sticky;left:0;z-index:1;background:var(--ui-bg-card)}
.kd-tip{display:flex;align-items:center;gap:8px;margin:0 0 8px;padding:6px 6px 6px 12px;border:1px solid var(--ui-stroke-secondary);border-radius:10px;background:var(--ui-bg-card)}
.kd-tip p{flex:1;min-width:0;font-size:${PHONE_TEXT_PX}px;overflow-wrap:anywhere}
`

function splitSelectors(text) {
  const parts = []
  let depth = 0
  let start = 0
  for (let index = 0; index < text.length; index += 1) {
    if (text[index] === '(') depth += 1
    else if (text[index] === ')') depth -= 1
    else if (text[index] === ',' && depth === 0) {
      parts.push(text.slice(start, index).trim())
      start = index + 1
    }
  }
  parts.push(text.slice(start).trim())
  return parts.filter(Boolean)
}

// Every style rule of a stylesheet with the at-rule it sits in (one level, as the desk's sheets have); keyframes are
// skipped, they hold no text sizes.
export function styleRules(css) {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, '')
  const rules = []
  let at = null
  let index = 0
  while (index < text.length) {
    const open = text.indexOf('{', index)
    if (open < 0) break
    const head = text.slice(index, open).trim()
    if (head.startsWith('@keyframes')) {
      let depth = 0
      let cursor = open
      do {
        if (text[cursor] === '{') depth += 1
        else if (text[cursor] === '}') depth -= 1
        cursor += 1
      } while (depth > 0)
      index = cursor
      continue
    }
    if (head.startsWith('@')) {
      at = head.replace(/\s+/g, ' ')
      index = open + 1
      continue
    }
    const close = text.indexOf('}', open)
    const decls = {}
    for (const part of text.slice(open + 1, close).split(';')) {
      const colon = part.indexOf(':')
      if (colon > 0) decls[part.slice(0, colon).trim()] = part.slice(colon + 1).trim()
    }
    rules.push({ at, selectors: splitSelectors(head), decls })
    index = close + 1
    const shut = text.slice(index).match(/^\s*\}/)
    if (shut && at) {
      at = null
      index += shut[0].length
    }
  }
  return rules
}

function fontSizeOf(decls) {
  if (decls['font-size'] !== undefined) return decls['font-size']
  if (decls.font === undefined) return null
  if (decls.font === 'inherit') return 'inherit'
  throw new Error(`phoneTextFloor: font shorthand "${decls.font}" is not carried; set font-size on its own`)
}

// Every font-size rule of `css` again under `.kd-phone`, its size raised to PHONE_TEXT_PX when under it. All of them,
// not only the small ones: each copy has one class more than its source, so among the copies the cascade is the desk's
// own (same order, same relative weight), and a larger size that used to win over a small one still does.
export function phoneTextFloor(css) {
  const lines = []
  for (const rule of styleRules(css)) {
    const size = fontSizeOf(rule.decls)
    if (size == null) continue
    const found = /^([\d.]+)px$/.exec(size)
    const value = found ? `${Math.max(Number(found[1]), PHONE_TEXT_PX)}px` : size
    const line = `${rule.selectors.map(selector => `.kd-phone ${selector}`).join(',')}{font-size:${value}}`
    lines.push(rule.at ? `${rule.at}{\n${line}\n}` : line)
  }
  return `${lines.join('\n')}\n`
}

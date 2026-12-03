// Research: this window's one-minute yes bars, the last settled windows, and the written read (never a pick).
import { useEffect, useRef, useState } from 'react'
import { h } from '../jsx.mjs'
import { barGeometry, clockLabel, isSettled, timeLabel } from '../format.mjs'
import { hasSnapshot, readingLine, red } from '../ui.mjs'
import { registerWidget } from '../registry.mjs'

// The chart is drawn at the width it is shown, so its type is real type at the dock and wide alike; the first and
// last bars are labelled always, every bar when there is room.
function BarChart({ bars, timeZone }) {
  const box = useRef(null)
  const [width, setWidth] = useState(640)
  useEffect(() => {
    const node = box.current
    if (!node || typeof ResizeObserver === 'undefined') return undefined
    const watcher = new ResizeObserver(entries => {
      const next = Math.round(entries[0].contentRect.width)
      if (next >= 200) setWidth(next)
    })
    watcher.observe(node)
    return () => watcher.disconnect()
  }, [])
  const geometry = barGeometry(bars, timeZone, width)
  const bottom = 160
  const labelled = new Set(geometry.bars.length <= Math.floor(width / 90) ? geometry.bars.map((_, index) => index) : [0, geometry.bars.length - 1])
  return h('div', { ref: box },
    h('svg', { className: 'fdesk-chart', viewBox: `0 0 ${geometry.width} ${geometry.height}`, width: geometry.width, height: geometry.height, role: 'img', 'aria-label': geometry.bars.map(bar => bar.label).join(', ') },
      h('line', { x1: 44, y1: 16, x2: 44, y2: bottom, stroke: 'currentColor', strokeOpacity: 0.12 }),
      h('line', { x1: 44, y1: bottom, x2: geometry.width - 12, y2: bottom, stroke: 'currentColor', strokeOpacity: 0.12 }),
      ...geometry.ticks.map((tick, index) => h('text', { key: `tick-${index}`, x: 6, y: tick.y + 4, fill: 'currentColor', fillOpacity: 0.75, fontSize: 13 }, tick.label)),
      ...geometry.bars.map((bar, index) => h('g', { key: `bar-${index}` },
        h('rect', { x: bar.x, y: bar.y, width: bar.width, height: bar.height, fill: bar.up ? 'var(--ui-cyan)' : 'var(--ui-red)' }),
        labelled.has(index)
          ? h('text', { x: index === geometry.bars.length - 1 && geometry.bars.length > 1 ? bar.x + bar.width : bar.x, y: 182, fill: 'currentColor', fillOpacity: 0.8, fontSize: 13, textAnchor: index === geometry.bars.length - 1 && geometry.bars.length > 1 ? 'end' : 'start' }, bar.label)
          : null))),
  )
}

function Research({ shot, onRefresh }) {
  if (!hasSnapshot(shot)) return readingLine()
  const bars = (shot.bars || []).filter(bar => bar && bar.yes_close_cents != null)
  const settled = [...(shot.settled || [])].filter(isSettled).reverse()
  const count = `${bars.length} one-minute bar${bars.length === 1 ? '' : 's'}`
  return h('section', { className: 'fdesk-grid kalshi-research' },
    h('div', { className: 'fdesk-card' },
      h('h2', null, `Yes price · this window only · ${count}`),
      !bars.length
        ? (shot.bars_error ? red(`Bars read failed: ${shot.bars_error}`) : null)
        : h(BarChart, { bars, timeZone: shot.timezone }),
      h('p', { className: 'fdesk-fine kalshi-bars-line' }, !bars.length && !shot.bars_error
        ? `${count} returned. No older bars. The window just opened; the first bar lands at the next minute.`
        : `${count} returned. No older bars.`),
      settled.length
        ? h('div', { className: 'fdesk-path' }, ...settled.map(row => h('div', { className: 'fdesk-chip', key: row.ticker },
          h('b', { className: row.result === 'yes' ? 'up' : 'down' }, String(row.result).toUpperCase()),
          clockLabel(row.close_time, shot.timezone))))
        : null,
      h('p', { className: 'fdesk-fine' }, `Last settled windows, oldest on the left, closes in ${timeLabel(settled[0] ? settled[0].close_time : null, shot.timezone).replace(/^.*\s/, '') || 'CT'}. Green paid $1. Red paid $0.`)),
    h('div', { className: 'fdesk-card' },
      h('h2', null, 'Written read · information, not a pick'),
      h('div', { className: 'fdesk-not-pick' }, 'Not a pick'),
      h('p', { className: 'fdesk-read kalshi-read' }, shot.read || '—'),
      h('div', { className: 'fdesk-actions' }, h('button', { type: 'button', className: 'fdesk-btn', onClick: onRefresh }, 'Refresh read')),
      h('p', { className: 'fdesk-fine' }, 'The read states the price, the line, the spot and the path. It never says buy, sell or recommend; the desk refuses a read that does.')),
  )
}

function ResearchWidget({ state, store }) {
  return h(Research, { shot: state.shot, onRefresh: store.refreshNow })
}

registerWidget({ id: 'research', title: 'Research', defaultOn: false, span: 12, minSpan: 3, dock: null, render: ResearchWidget })

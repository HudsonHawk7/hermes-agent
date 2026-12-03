// Positions and watchlist: a narrow rail. "Positions" lists every held market with its side, its bid and how far that
// bid moved since the day started; "Watchlist" lists the pinned markets (kalshi.watchlist, newest pin first) with
// the yes bid and its move against Kalshi's price a day ago. A row opens its market on the desk. Pinned markets are
// quoted by the feed after the positions and the selected market (8 books at most); a pin without a book shows
// Kalshi's listed quote and says so. A settled pin shows its result and offers Remove.
import { useEffect, useId, useState } from 'react'
import { h } from '../jsx.mjs'
import { restReason } from '../pane.mjs'
import { isSettled, oldWords, priceText, quoteWord, unitsOf } from '../format.mjs'
import { PinButton, hasSnapshot, paperNote, readingLine, red } from '../ui.mjs'
import { registerWidget } from '../registry.mjs'
import { knownMarket, marketQuote, namer, quoteAgeMs, watchlistTickers } from '../store.mjs'
import { livePortfolio } from '../portfolio-model.mjs'

// "▲ +3¢ today": the arrow, the sign and the words together, so the move never rests on colour alone.
function moveWords(units, since) {
  if (units == null) return { text: `no change ${since} known yet`, cls: '' }
  if (units === 0) return { text: `no change ${since}`, cls: '' }
  return { text: `${units > 0 ? '▲ +' : '▼ −'}${priceText(Math.abs(units))} ${since}`, cls: units > 0 ? 'up' : 'down' }
}

// A settled pin's way off the list; a refusal is said beside it.
function RemoveButton({ ticker, words, onPin }) {
  const [state, setState] = useState({ busy: false, error: null })
  async function remove() {
    setState({ busy: true, error: null })
    try {
      await onPin(ticker, false)
      setState({ busy: false, error: null })
    } catch (error) {
      setState({ busy: false, error: restReason(error) })
    }
  }
  return h('span', { className: 'kd-pinbox' },
    h('button', { type: 'button', className: 'kd-ghost kd-rail-remove', 'aria-label': `Remove ${words} from the watchlist`, disabled: state.busy, onClick: remove }, 'Remove'),
    state.error ? h('span', { className: 'kalshi-null fdesk-null kd-pin-error', role: 'alert' }, state.error) : null)
}

function RailRow({ ticker, words, meta, move, onOpen, extra = null, old = null }) {
  return h('li', { className: 'kd-rail-row', 'data-ticker': ticker },
    h('button', { type: 'button', className: 'kd-rail-open', onClick: onOpen },
      h('span', { className: 'kd-rail-name' }, words),
      h('span', { className: `kd-rail-meta kd-num${old ? ' kd-stale-v' : ''}` }, meta),
      old ? h('span', { className: 'kd-old kd-rail-old' }, old) : null,
      move ? h('span', { className: `kd-rail-move kd-num ${move.cls}` }, move.text) : null),
    extra)
}

function WatchlistWidget({ state, store }) {
  const uid = useId()
  const portfolio = livePortfolio(state, store.now())
  const positions = portfolio ? portfolio.positions : []
  const watchKey = [...new Set(positions.map(item => item.ticker))].join(',')
  useEffect(() => {
    store.watch(`watchlist${uid}`, watchKey ? watchKey.split(',') : [])
    return () => store.watch(`watchlist${uid}`, [])
  }, [store, uid, watchKey])
  const shot = state.shot
  if (!hasSnapshot(shot)) return readingLine()
  const name = namer(state, store.now())
  const nameOf = (ticker, title = null) => {
    const row = knownMarket(state, ticker)
    return row ? name(row) : (title || ticker)
  }
  const open = ticker => store.selectMarket(ticker, knownMarket(state, ticker))
  const pins = watchlistTickers(state)
  const watch = shot.watchlist || {}
  let held
  if (!portfolio) held = state.portfolioError ? red(`The positions could not be read: ${state.portfolioError}`) : h('p', { className: 'kalshi-reading fdesk-reading' }, 'Reading the positions…')
  else if (!positions.length) held = h('p', { className: 'fdesk-fine kd-rail-empty' }, 'No position held.')
  else {
    held = h('ul', { className: 'kd-rail-list', 'aria-label': 'Positions' },
      ...positions.map(position => {
        const SIDE = String(position.side).toUpperCase()
        const mark = position.mark_cents == null ? 'no bid' : `${position.mark_cents}¢ bid`
        return h(RailRow, {
          key: position.key,
          ticker: position.ticker,
          words: nameOf(position.ticker, position.title),
          meta: `${SIDE} · ${position.contracts} held · ${mark}`,
          old: position.stale ? oldWords(position.age_ms) : null,
          move: moveWords(position.change_cents == null ? null : position.change_cents * 100, 'today'),
          onOpen: () => open(position.ticker),
        })
      }))
  }
  const pinned = pins.length
    ? h('ul', { className: 'kd-rail-list', 'aria-label': 'Watchlist' },
      ...pins.map(ticker => {
        const row = knownMarket(state, ticker)
        const quote = row ? marketQuote(state, row) : null
        const words = row ? name(row) : ticker
        if (quote && isSettled(quote)) {
          return h(RailRow, {
            key: ticker,
            ticker,
            words,
            meta: `Settled ${String(quote.result).toUpperCase()}`,
            move: null,
            onOpen: () => open(ticker),
            extra: h(RemoveButton, { ticker, words, onPin: store.pin }),
          })
        }
        const live = state.live && state.live.markets ? state.live.markets[ticker] : null
        const bid = quote && live ? unitsOf(quote.yes_bid_dollars) : null
        const before = quote ? unitsOf(quote.previous_yes_bid_dollars) : null
        const source = !live ? 'no quote yet' : quote.quote_source === 'book' ? 'book' : 'listed quote'
        return h(RailRow, {
          key: ticker,
          ticker,
          words,
          meta: `Yes bid ${live ? quoteWord(quote, 'yes', 'bid') : '—'} · ${source}`,
          old: live && quote.stale === true ? oldWords(quoteAgeMs(state, quote, store.now())) : null,
          move: live ? moveWords(bid == null || before == null ? null : bid - before, 'vs a day ago') : null,
          onOpen: () => open(ticker),
          extra: h(PinButton, { ticker, words, pinned: true, onPin: store.pin }),
        })
      }))
    : h('p', { className: 'fdesk-fine kd-rail-empty' }, 'No pinned market. Press ☆ on a market to pin it here.')
  return h('section', { className: 'kd-rail' },
    h('h3', { className: 'kd-rail-title' }, 'Positions'),
    held,
    h('h3', { className: 'kd-rail-title' }, 'Watchlist'),
    watch.error ? red(watch.error) : null,
    pinned,
    h('p', { className: 'fdesk-fine kd-rail-fine' }, `${pins.length} of ${watch.max || 30} pinned. Pinned markets are quoted after your positions and the selected market; one without a fresh book shows Kalshi's listed quote and says so.`))
}

registerWidget({ id: 'watchlist', title: 'Positions and watchlist', defaultOn: true, span: 3, minSpan: 2, dock: null, note: paperNote(), render: WatchlistWidget })

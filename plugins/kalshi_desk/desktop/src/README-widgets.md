# Desk widgets

The desk is one canvas of widgets, drawn in the right-dock pane and on the full `/kalshi` page, both on one store
(`src/store.mjs`). A widget is one file in `src/widgets/`, registers itself when the bundle loads, and draws from that
store. build.mjs does not ship this file.

## Register: `registerWidget({ id, title, defaultOn, span, minSpan, maxSpan, dock, render, note })` (src/registry.mjs)

- `id`: lowercase, `/^[a-z][a-z0-9_-]*$/`, unique. It is the key in saved layouts: renaming it drops it from them.
- `title`: the header, the "+ Title" menu entry, and the "Close Title widget" button name.
- `defaultOn`: `true` puts it on the default canvas, which Reset layout restores.
- `span`: integer 1-12, columns of the 12-column grid when the canvas is 720 px or wider; one column below.
- `minSpan`, `maxSpan`: optional integers 1-12 (defaults 1 and 12) with `minSpan <= span <= maxSpan`: the narrowest
  and widest a person can resize the widget to. Declare a `minSpan` when the widget's content stops reading below it.
- `dock`: `null`, or `'right'` for a widget always shown in a right column (no grip, close or expand). Under 720 px
  a docked widget comes first, above the canvas. A saved layout cannot put a docked widget on the canvas.
- `render`: a React component, called as `render({ state, store })`.
- `note`: optional, a function of `state` that returns a short header line or `null` (the ticket's "Book: owner").

A bad entry throws at load, naming the field. The shipped widgets, in `ORDER`:

| id | title | span | minSpan | default | dock |
|----|-------|------|---------|---------|------|
| `market` | Market | 6 | 3 | on | |
| `orderbook` | Order book | 3 | 2 | on | |
| `review` | Market review | 3 | 2 | on | |
| `ticket` | Paper ticket | 4 | | on | right |
| `paperbook` | Paper book | 12 | 4 | on | |
| `research` | Research | 12 | 3 | | |
| `opening` | Opening limits | 12 | 4 | | |
| `realticket` | Real ticket | 6 | 3 | | |

`realticket` has no controls: it says "Live trading is not installed in this build." (`LIVE_NOT_INSTALLED` in ui.mjs)
and what a live ticket would need. Opening limits keeps the paper rule only (the "Paper rule" switch); its live box
says the same sentence and has no button.

## Resize

Every canvas widget has a corner handle, a button named "Resize <Title>". Drag it, or focus it and use the arrow
keys: left/right one column narrower/wider, up/down one row shorter/taller (a row is `ROW_PX` 120 px plus an 8 px gap;
1 to 10 rows). Width is clamped to the widget's `minSpan`..`maxSpan`; a widget never resized is as tall as its
content. Each change is said in the live region ("Market is now 2 wide, 1 tall") and saved in `layout.sizes`
(`{ id: { w, h } }`, only for widgets that left their default). Reset layout clears every size. There is no edit
mode: the handle is always there. A docked widget has no handle. The frame carries `data-size` ("6x3", or "6xauto").

## Read: `state` (a plain object, replaced on every change)

- `shot`: the last /snapshot (`BOOT_SHOT` before the first read; `shot.read_error` when a read failed). Times are
  drawn in `shot.timezone`.
- `live`, `liveAsked`, `liveAt`, `liveError`, `tick`, `flash`: the last /live answer, the tickers it was asked for,
  when it arrived (`store.now()` ms), why the last read failed, an answer counter, and which numbers moved.
- `liveDropped`: true when the last answer was over `DROP_MS` (15 s) old and was thrown away (after an idle tab, a
  sleep, or reads that kept failing). The LIVE chip then says "Reconnecting" and no old number is drawn.
- `shot.mode` / `shot.modes`: the desk's one mode (`paper`) and every mode with `available` and, when not, `reason`.
  Live is never available in this build. `shot.endpoints` names the read addresses in use; `shot.notes` holds the
  sentences about a refused address or a change that needs a restart.
- `markets`, `marketsError`: the last /markets/list (`null` while a list is loading).
- `history`: `{ ticker, minutes, market, bars, error, rows, rowsError }` from /market/history, or `null`. `rows` are
  this owner's paper rows on that market; the chart marks their fills.
- `selection`: `{ series, event, ticker, range }`; `range` is one of `RANGES`: `live`, `5m`, `15m`, `1h`.
- `ticket`: the shared paper draft `{ side: 'yes'|'no', count, limit, auto }`. While `auto`, `limit` is the selected
  market's ask on `side`, rounded up to a whole cent; it is blank when there is no ask to follow.
- `layout`: `{ v, order, expanded }`; `layoutKept` is false when the host gave no storage or a write failed.
- `switching`: the owner whose desk is being read after a bot switch, else `null`.

Selectors in store.mjs: `selectedTicker`, `selectedMarket` (the row with its /live quote laid over it),
`marketQuote(state, row)`, `namer(state, now)` (returns `row => words`), `knownMarket(state, ticker)`,
`tickerName(state, now, ticker)`, `spotPrice`, `liveStatus(state, now, timeZone)`, `flashClass(state, key)`,
`quoteAgeMs`, `bookFor(state, ticker)`, `staleBookReason(state, ticker, now)` (the sentence under a Buy or Close that
is off because that market's book is old; `null` when it is fresh), `booksAsked(state)` (the books /live is asked
for: the selected market, then held markets newest first, `MAX_BOOKS` 8 at most) and `readingTestData(state)`.
Flash keys: `spot`, `<ticker>:<field>` for the `*_dollars` quote fields, `book:<yes_bids|no_bids>:<dollars>`.

Name a market with `namer(state, store.now())(row)` ("BTC above $53,056.10 at 9:30 AM (15 min)") and show its ticker
as small secondary text: `marketLabel(words, ticker)` from ui.mjs does both, and shows a market the desk cannot name
as its ticker once. Format prices with `deciCents` / `quoteWord` / `quotePrice` / `ladder` from format.mjs: they read
the `*_dollars` strings and keep Kalshi's tenth of a cent; the whole-cent `*_cents` fields are only a fallback.

Shared view pieces: ui.mjs (`useDesk`, `nullLine`, `readingLine`, `hasSnapshot`, `red`, `tone`, `kpi`, `fact`,
`setrow`, `gate`, `marketLabel`) and paper-ui.mjs (`PaperSetup`, the settings door; `CloseButton`; `paperFacts(shot)`).

## Act: `store`

`selectMarket(ticker)`, `setSeries(series)`, `setEvent(event)`, `setRange(range)`, `setTicket(patch | fn)`,
`setLayout(layout)`, `refreshNow()`, `watch(widgetId, tickers)`, `setMode(mode)` (POST /mode; the backend refuses
`live` with its reason), and the paper writes `saveRule(form)`, `setupPaper(form)`, `addPaperFill(body)`,
`closePaper(id)`. A write POSTs through `ctx.rest`, then re-reads the
snapshot. While the desk is switching owners a write is refused before any POST ("Switching to X's desk; reading it
now. Nothing was sent."). Paper only: no action sends an order. `watch` names the tickers a widget shows so /live
quotes them with the selected one (60 at most); set it in an effect under an id made with `useId()` (the pane and the
page can both be mounted) and clear it (`[]`) on unmount.

## Timers

They run while the pane is the visible tab or the `/kalshi` page is mounted: /live every 1 s (a read that has not
answered in 4 s is given up, said on the LIVE chip, and asked again on the next tick), /markets/list every 30 s,
/snapshot every 5 s until a read succeeds and after a failed one, else every `poll_seconds`, else
`poll_default_seconds`, never under 5 s. A changed interval replaces its timer. When neither is on screen every timer
is cleared, and a tick already queued reads nothing. A /live or /snapshot answer for another owner drops the
selection, the markets, the history and the last /live answer, and re-reads the markets (and the snapshot, when /live
said it) at once. When the host unloads the plugin, the desk lets go of the host's visibility atom and stops for good.

## What the desk does with the backend's answers

- `/live` carries `boot`. A new `boot` (or, from a backend that sends none, a `seq` that went back) drops the spot
  tail and asks again at once without `since_seq`. The tail keeps its newest 900 points.
- `book` can be `null` with `feed.book.note`: the order book draws the note as a sentence, not an old book.
- Each quote says where it came from: `quote_source` `book` (a fresh order book) or `list` (the market list), with
  `quote_ts_ms`. The market shows a source line (`sourceWords` in format.mjs: "from the order book, 0.3 s old");
  when the list is 2¢ or more off the book (`feed.kalshi.list_lag`), `lagWords` says so in one sentence.
- A quote older than `STALE_MS` (3 s) is `stale`: drawn dimmed with "N s old" in amber. Over `DROP_MS` (15 s) the
  backend leaves it out. A ticker /live was asked for and left out of `markets` is `missing`: it reads "no fresh
  quote" with no number, and the ticket's limit does not follow it.
- Buy and Close are off while that market's book is stale, with the reason under the button.
- The LIVE chip names each lane ("book 0.3 s · list 0.9 s · spot 0.1 s"), amber past 3 s; a lane with nothing yet
  reads "starting", one whose last value was dropped reads "reconnecting", never an age over 15 s. One banner line,
  the worst lane's, says why (a failed read, the spot stream down).
- `endpoints` that are not Kalshi's put "TEST DATA (not the market)" in the top bar; paper rows filled on them carry
  `test_data: true` and say so in the history.
- A 99.5¢ ask is said in one sentence: paper buys in whole cents up to 99¢.
- Rows in the paper history and orders have an "Open <ticker>" button (and a row click) that selects that market.

## The page

`plugin.mjs` registers three contributions: the pane (`PANES_AREA`), a page at `/kalshi` (`ROUTES_AREA`, title
"Kalshi desk"), and a sidebar row "Kalshi desk" (`SIDEBAR_NAV_AREA`, codicon `graph-line`) that opens it. The pane's
top bar has "Open full desk", which calls `host.navigate('/kalshi')`; a host without `navigate` gets no button.

## The web dashboard page (the phone)

The same sources build a second bundle for the web dashboard: `dashboard/dist/index.js` and `dashboard/dist/style.css`,
named by `dashboard/manifest.json` (tab `/kalshi`, "Kalshi desk", in the dashboard's Plugins group). build.mjs writes
all three outputs from one `ORDER`; the dashboard bundle swaps `plugin.mjs` for `phone.mjs` + `dashboard-entry.mjs`,
runs as a classic script, and takes React and `fetchJSON` from `window.__HERMES_PLUGIN_SDK__`, so a widget added to
`ORDER` is on both hosts with no other step.

- Backend: every read and write goes through the SDK's `fetchJSON` on `/api/plugins/kalshi_desk/<path>`, the
  dashboard's own sign-in (session token on loopback, the sign-in cookie behind the password gate).
- Timers: as above, on screen meaning the page is mounted AND `document.visibilityState` is `visible`; a hidden tab or
  a locked phone reads nothing, and the timers come back at once when it is visible again.
- Under 700 px (`PHONE_QUERY` in phone.mjs) the canvas is one column in the saved order, no grip or resize; each
  widget header has Move up, Move down and Close; the top bar wraps with the mode switch and the LIVE chip first;
  tables scroll in their own box with the first column pinned; controls are 44 px; no text under 14 px (style.css
  re-states every desk font size under `.kd-phone`, raised to 14 where smaller); a `title` note shows on tap or focus.
- The phone layout is its own: `phone.layout.v1` (localStorage `hermes.plugin.kalshi_desk.phone.layout.v1`), apart
  from the wide one.
- style.css maps the desk's `--ui-*` tokens onto the dashboard theme (dashboard-css.mjs); the bundle carries none.

## Add a widget

1. Write `src/widgets/<id>.mjs` and end it with `registerWidget(...)`. Build views with `h()` from jsx.mjs.
2. Add `'widgets/<id>.mjs'` to `ORDER` in build.mjs, after `registry.mjs` and `store.mjs`, before `topbar.mjs`.
   Its place in `ORDER` is its place in "+ Widget".
3. The bundle is one scope: top-level names are unique across every file; each import stays on one line; outside
   src only `@hermes/plugin-sdk`, `react` and `react/jsx-runtime` may be imported.
4. Text is `--ui-text-secondary` or stronger; coloured text uses `--kd-up`, `--kd-down`, `--kd-amber` or
   `--kd-accent` (canvas-css.mjs), which pass WCAG AA on the host's dark and light cards. No all-caps body text.
5. No text under 13 px: no `font-size` under 13px in canvas-css.mjs and no SVG `fontSize` under 13 in a widget.
   desk-theme.mjs is the shared stylesheet carried byte for byte; each of its rules under 13 px is raised by a
   `.kd <selector>` rule in canvas-css.mjs. canvas.test.mjs checks all three.
6. A control that cannot work yet is not drawn.
7. `node plugins/kalshi_desk/desktop/build.mjs`, then the same with `--check`, then
   `node --test "plugins/kalshi_desk/desktop/tests/*.test.mjs"`. mount.test.mjs drives the bundle through Desktop's
   React and jsdom and fails on any console.error, React warning or unread rejection; dashboard.test.mjs does the
   same for the dashboard bundle at 390 x 844, and checks every registered widget renders on the phone.
8. A dashboard bundle change moves the pins in `dashboard/e2e/kalshi-phone.spec.ts` (`git hash-object` of each file).

The layout is kept through `ctx.storage` under `layout.v1` (localStorage `hermes.plugin.kalshi_desk.layout.v1`).
Bump `LAYOUT_VERSION` in layout.mjs only when an old saved layout can no longer be read; a new widget does not need it.

## Deliberately not in this build

- Cancel for a resting paper limit: the backend has no cancel route. A limit rests until it fills or its market
  closes.
- A Buy/Sell switch and expiry chips: paper sells only through Close, at the bid.
- Workspace tabs, the Auto-trader, Post only and 1-tap: nothing behind them yet.
- A bottom-sheet ticket under 720 px: the ticket is the first widget there instead.
- Fill marks on the LIVE spot chart: fills are marked on the 5m, 15m and 1H bars, where the scale is the contract's
  price.

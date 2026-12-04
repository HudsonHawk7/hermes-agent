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
  A widget fed by the paper book (the Portfolio, the rail, the ticket, Opening limits, the Contest) wraps its note in
  `paperNote` (ui.mjs): in Live mode the header says "Paper" in words, since Live is the Kalshi account and these
  numbers are not. Its own note follows ("Paper · Book: owner"); in Paper mode only its own note shows.

A bad entry throws at load, naming the field. The shipped widgets, in `ORDER`:

| id | title | span | minSpan | default | dock |
|----|-------|------|---------|---------|------|
| `market` | Market | 6 | 3 | on | |
| `orderbook` | Order book | 3 | 2 | on | |
| `review` | Market review | 3 | 2 | on | |
| `watchlist` | Positions and watchlist | 3 | 2 | on | |
| `ticket` | Paper ticket | 4 | | on | right |
| `portfolio` | Portfolio | 9 | 4 | on | |
| `research` | Research | 12 | 3 | | |
| `opening` | Opening limits | 12 | 4 | | |
| `realticket` | Real ticket | 6 | 3 | | |
| `contest` | Contest | 12 | 6 | on | |
| `account` | Account | 6 | 3 | | |

`realticket` has no controls: it says the top bar's reason Live cannot be chosen (`shot.modes.live.reason`), else
the desk's own sentence on sending a real order (`shot.modes.live.send_reason`, the words the top bar and Account
draw), else, before the first read, `LIVE_NOT_INSTALLED` (ui.mjs); and what a real order like the draft would cost.
Opening limits keeps the paper rule only (the "Paper rule" switch); its live box says `LIVE_NOT_INSTALLED` and has no
button.

`account` connects the owner's Kalshi account. It reads `/live/status` once on mount and after each of its own
writes (`store.liveRead` / `store.liveWrite`), never on a timer. Not connected, it draws three numbered steps:
1. "Create a key on this computer" (POST /live/key/generate; the desk makes an Ed25519 pair and answers only the
   public key), with the Production | Demo choice (POST /settings `kalshi.live_environment`);
2. the public key read-only, "Copy public key" (`navigator.clipboard`, else the key is selected and the widget says
   how to copy it), Kalshi's paste steps, and "Open Kalshi's API keys page" (a plain `target=_blank rel=noopener`
   link);
3. the Key ID box and "Save and test" (POST /live/key/id, then POST /live/key/test: reads only).
Connected, it shows the environment, fingerprint, the key's scopes in words, the last test, "Test again" and
"Disconnect" (asks first; POST /live/key/clear). Caps are edited here only in Live mode (POST /live/arm). In Live
it says "Armed: caps $X per order, $Y per day." or "Not armed: " and the status's `armed_reason`, then the status's
`send_reason` as it comes (this build: it cannot send a real order; it never says a send is ready). It never
asks for, shows or accepts a private key, and uses nothing a phone browser lacks: controls are at least 44 px.
The top bar's "Connect account" opens it; Reset layout in Live mode keeps it.

`portfolio` replaced `paperbook`. `RENAMED_WIDGETS` in layout.mjs maps the old id in a saved layout (its place,
`expanded`, `sizes` and `known`) to `portfolio`, and puts `watchlist` just before it when that layout never knew the rail.

## The portfolio shape: `GET /portfolio`

One shape for any account, so the Portfolio and the rail draw a paper book today and a Kalshi account when a live
adapter answers the same keys. The paper answer is `portfolio.build(cfg)` (plugins/kalshi_desk/portfolio.py).
Cents are integers; times are ISO strings unless named `_ms`.

```
{ mode: "paper"|"live", source: "paper"|"live", as_of_ms,
  summary: { value_cents, cash_cents, positions_value_cents, reserved_cents,
             change_today_cents, change_today_pct, change_today_since, day_start_value_cents,
             unrealized_cents, unrealized_pct, realized_cents, fees_paid_cents, starting_cash_cents, before_fees },
  positions: [{ key: "<ticker>:<side>", ticker, side, title, contracts, cost_cents, average_cents,
                mark_cents, mark_source: "book"|"list"|null, value_cents, unrealized_cents, unrealized_pct,
                day_start_mark_cents, change_cents, stale, age_ms, opened_at, test_data, rows: [paper row ids] }],
  orders:    [{ id, ticker, title, action: "buy"|"sell", side, filled, contracts, limit_cents,
                current_cents, current_kind: "ask"|"bid", current_source, cash_held_cents, fees_cents,
                placed_at, expires: { kind: "market_close"|"time"|"gtc", at }, note, edits, test_data }],
  history:   [{ id, order_id, at, kind: "fill"|"sell"|"close"|"settle"|"cancel"|"expire"|"edit", action, side,
                ticker, title, contracts, price_cents, fee_cents, fee_centicents, pnl_cents, result, reason,
                edit?: { contracts: [old, new], limit_cents: [old, new] }, test_data }],   newest first
  notes: [sentences] }
```

- `value_cents` = cash + positions at their bid + cash held for resting buys. "Change today" is the value against
  `day_start_value_cents`, the equity the ledger held before the day's first write (`change_today_since`); the widget
  says "since you started today at <time>". With no day start, the change is `null` and said so.
- `positions` are grouped by market and side. A position's mark is the feed's order book bid, else the last read's
  listed bid, and says which; `null` when nothing bids (it counts as $0.00 and `notes` says so). A book past the
  stale rule (3 s; held up to 15 s) still marks it, as it prices the market's /live row, with `stale: true` and its
  `age_ms`; the Portfolio and the rail show that price dimmed with "N s old", as the Market card does.
- Between reads, `livePortfolio(state, now)` (portfolio-model.mjs) re-marks positions and reprices orders from /live, so
  the numbers move every second; the summary is re-added from the day-start value.
- `source: "live"` draws "Kalshi account" instead of "Paper portfolio", read only: no Sell, Close, edit or cancel,
  and no paper lines.

Paper orders and sells (paper.py): a buy fills at the book's ask when the limit reaches it, else rests; a sell
(`action: "sell"`) fills at the book's bid when the bid reaches the limit, else rests as a take-profit; it never sells
more than is held less what other resting sells cover (no shorting). Every resting order expires when its market
closes. `POST /paper/cancel {id}` or `{ticker}` cancels one or every order resting there; `POST /paper/edit
{id, contracts?, limit_cents?}` changes one (an edit that reaches the book fills by the same rule). `POST /paper/close
{id}` sells a held row at the bid now or refuses.

Watchlist: `kalshi.watchlist` holds at most 30 tickers, newest pin first (`snapshot.watchlist`: `{ tickers, max,
setting, error }`); `POST /watchlist {ticker, pinned}` answers the same object. The feed quotes the pinned markets in
/live; books go to positions first, then the selected market, then pins, 8 at most.

Search: `GET /markets/search?q=` (2-80 characters) answers `{ query, results, total, shown, events_indexed,
index_age_s, notes }`, at most 25 open markets, soonest close first, one row per market (each outcome of a
multi-outcome event is its own row), priced from Kalshi's listed quote. search.py says how the index is read.

## Resize

Every canvas widget has a corner handle, a button named "Resize <Title>". Drag it, or focus it and use the arrow
keys: left/right one column narrower/wider, up/down one row shorter/taller (a row is `ROW_PX` 120 px plus an 8 px gap;
1 to 10 rows). Width is clamped to the widget's `minSpan`..`maxSpan`; a widget never resized is as tall as its
content. Each change is said in the live region ("Market is now 2 wide, 1 tall"; a press past a limit adds "that is
as far as it goes") and saved in `layout.sizes`
(`{ id: { w, h } }`, only for widgets that left their default). Reset layout clears every size. There is no edit
mode: the handle is always there. A docked widget has no handle. The frame carries `data-size` ("6x3", or "6xauto").

Every press of Move, Resize, Close, + Widget, Expand and Reset layout is acknowledged by said.mjs, the same words
twice included: a new node in the polite live region (`.kd-sr`) and the same words in the bar (`.kd-said`) for
`SAID_MS` 5 s. Reset on a layout that is already the default says "Layout is already the default"; a move at an edge
says "<Title> is already at position N of M".

## Read: `state` (a plain object, replaced on every change)

- `shot`: the last /snapshot (`BOOT_SHOT` before the first read; `shot.read_error` when a read failed). Times are
  drawn in `shot.timezone`.
- `live`, `liveAsked`, `liveAt`, `liveError`, `tick`, `flash`: the last /live answer, the tickers it was asked for,
  when it arrived (`store.now()` ms), why the last read failed, an answer counter, and which numbers moved.
- `liveDropped`: true when the last answer was over `DROP_MS` (15 s) old and was thrown away (after an idle tab, a
  sleep, or reads that kept failing). The LIVE chip then says "Reconnecting" and no old number is drawn.
- `shot.mode` / `shot.modes`: the desk's one mode (`paper`) and every mode with `available` and, when not, `reason`.
  On the owner's desk `modes.live` also names what a Live click sends back: `environment`, `order_cap_usd` and
  `daily_cap_usd`; Live is available once that environment's key is connected. On any other desk Live is never
  available, `modes.live` names `owner_desk` (the default profile's display name) and `here`, and its reason says
  "Live trading is on <owner_desk>'s desk. You are on <here>'s." The host gives a plugin no profile switch, so
  the desk offers no button to go there. `modes.live.send_reason` is the desk's one sentence on sending a real
  order, drawn by the top bar's status line and the Real ticket. `modes.live.caps_note` is set when config's caps
  are not the caps this desk last armed with: a Live click then reads only, and the top bar draws the sentence
  beside the switch (Account shows it as the reason it is not armed). `shot.endpoints` names the read addresses in
  use; `shot.notes` holds the
  sentences about a refused address or a change that needs a restart.
- `markets`, `marketsError`: the last /markets/list (`null` while a list is loading). `markets.partial` is true when
  `open` may lack markets Kalshi has open (a read failed or ran out of its time budget, or Kalshi lists more than one
  read takes); the list says so.
- `history`: `{ ticker, minutes, market, bars, error, rows, rowsError }` from /market/history, or `null`. `rows` are
  this owner's paper rows on that market; the chart marks their fills.
- `selection`: `{ series, event, ticker, range, outside, kept }`; `range` is one of `RANGES`: `live`, `5m`, `15m`, `1h`.
  A market picked from the list is let go only when Kalshi says it ended (`marketEnded`: a result, an ended status
  or its close time passed); a read that does not carry it otherwise keeps it (`kept`, its last row in `outside`),
  so the ticket never changes market without a click or a real close.
  `outside` is the row of a market opened from outside the list on screen (a search result, a pin or a position in
  another series), so the desk keeps it selected through the list's re-reads.
- `ticket`: the shared paper draft `{ action: 'buy'|'sell', side: 'yes'|'no', count, limit, auto }`. While `auto`,
  `limit` is the selected market's ask on `side` (a buy, rounded up to a whole cent) or its bid (a sell, rounded
  down); it is blank when there is nothing to follow.
- `portfolio`, `portfolioError`: the last `GET /portfolio` (read after every good snapshot) and why the last read
  failed; a failed read keeps the one before it.
- `layout`: `{ v, order, expanded, known, sizes? }`; `layoutKept` is false when the host gave no storage or a write failed.
- `switching`: the owner whose desk is being read after a bot switch, else `null`.

Selectors in store.mjs: `selectedTicker`, `selectedMarket` (the row with its /live quote laid over it),
`marketQuote(state, row)`, `namer(state, now)` (returns `row => words`), `knownMarket(state, ticker)`,
`tickerName(state, now, ticker)`, `spotPrice`, `liveStatus(state, now, timeZone)`, `flashClass(state, key)`,
`quoteAgeMs`, `bookFor(state, ticker)`, `staleBookReason(state, ticker, now)` (the sentence under a Buy or Close that
is off because that market's book is old; `null` when it is fresh), `booksAsked(state, ticker)` (the books /live is
asked for: held markets newest first, then the selected market, `MAX_BOOKS` 8 at most; the feed adds pins after
them), `heldPositions(state)`, `watchlistTickers(state)` and `readingTestData(state)`.
portfolio-model.mjs: `livePortfolio(state, now)` (the portfolio with /live laid over it, or `null`), `sourceLabel`,
`ordersByMarket`, `sellRoom(portfolio, ticker, side)` (`{ held, covered, free }`), `eventWords`, `filterHistory`,
`feeEvents`.
Flash keys: `spot`, `<ticker>:<field>` for the `*_dollars` quote fields, `book:<yes_bids|no_bids>:<dollars>`.

Name a market with `namer(state, store.now())(row)` ("BTC above $53,056.10 at 9:30 AM (15 min)") and show its ticker
as small secondary text: `marketLabel(words, ticker)` from ui.mjs does both, and shows a market the desk cannot name
as its ticker once. Format prices with `deciCents` / `quoteWord` / `quotePrice` / `ladder` from format.mjs: they read
the `*_dollars` strings and keep Kalshi's tenth of a cent; the whole-cent `*_cents` fields are only a fallback.

Shared view pieces: ui.mjs (`useDesk`, `nullLine`, `readingLine`, `hasSnapshot`, `red`, `tone`, `kpi`, `fact`,
`setrow`, `gate`, `marketLabel`, `PinButton`: the ☆/★ named "Add <market> to the watchlist" / "Remove <market>
from the watchlist", its refusal said beside it) and paper-ui.mjs (`PaperSetup`, the settings door; `CloseButton`;
`paperFacts(shot)`).

## Act: `store`

`selectMarket(ticker, row?)` (a `row` from outside the list becomes `selection.outside`), `setSeries(series)`,
`setEvent(event)`, `setRange(range)`, `setTicket(patch | fn)`, `setLayout(layout)`, `refreshNow()`,
`loadPortfolio()`, `watch(widgetId, tickers)`, `setMode(mode)` (POST /mode; Live sends back `modes.live`'s
environment and caps, the arming click; Paper is the off; the backend refuses with its reason),
`liveWrite(path, body)` / `liveRead(path)` (the Account widget's live routes), `pin(ticker, pinned)` (POST
/watchlist), `searchKalshi(q)` (GET /markets/search), `sellFrom(position, row)` (opens the market and sets the
ticket to sell what is held at the bid), and the paper writes `saveRule(form)`, `setupPaper(form)`,
`addPaperFill(body)` (a buy or, with `action: 'sell'`, a sell), `closePaper(id)`, `closePosition(ids)`,
`cancelPaper({id} | {ticker})`, `editPaper({id, contracts?, limit_cents?})`. A write POSTs through `ctx.rest`, then
re-reads the snapshot and the portfolio. `later(fn, ms)` / `cancel(id)` are the store's timers (the search waits
`SEARCH_WAIT_MS` 400 ms after the typing stops).
While the desk is switching owners a write is refused before any POST ("Switching to X's desk; reading it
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
- Rows in the Portfolio's tabs have an "Open <ticker>" button (and a row click) that selects that market; so do the
  rail's rows and a search result.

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
  from the wide one. Both are read by the same `cleanLayout` (the `paperbook` rename and `known` below apply to each).
- style.css maps the desk's `--ui-*` tokens onto the dashboard theme (dashboard-css.mjs); the bundle carries none.
- On the phone the Portfolio's summary is two tiles a row, its tabs scroll sideways, its order tables follow the table
  rule above, and its edit fields are 16 px; the Positions and watchlist rail's rows are 44 px. `/portfolio` is read
  with each snapshot and the watchlist comes in the snapshot, so neither is read while the page is off screen.
- The Contest has its own source on the page (`createCup` in cup.mjs, bound in dashboard-entry.mjs as plugin.mjs binds
  it on Desktop): it reads only while a Contest widget is open and the page is on screen, `/cup/now` every 2 s and
  `/cup` every 30 s. Its stylesheet is contest-css.mjs, so the phone floor raises its sizes too; on the phone its
  tables stay tables (the narrow-container card layout is for Desktop) and follow the table rule above.
- The Account (off by default) reads `/live/status` once when it opens and after each of its own writes, on the phone
  as on Desktop: nothing on a timer, nothing while hidden. Its rules live in canvas-css.mjs, so the floor raises them;
  its Key ID box and its public-key box are 16 px like every field (`textarea` is in the 16 px field rule), and where
  the browser has no `navigator.clipboard` Copy selects the key in its box.
- A widget with its own stylesheet keeps it in a module of its own (as contest-css.mjs) and build.mjs adds that to
  the `phoneTextFloor` call, or its text is drawn under 14 px on the phone.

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
A saved layout records `known`, every canvas widget id it has seen: a default-on widget not in it joins the canvas
once, at the end; one in it but not in `order` was closed and stays closed. A layout saved before `known` existed
knows its own widgets plus `FIRST_DEFAULTS` (market, orderbook, review, paperbook, which is the Portfolio now).

## Deliberately not in this build

- Expiry choices other than the market's close: every paper order expires when its market closes. The shape carries
  `expires.kind` `time` and `gtc` for a live account; the Portfolio reads them.
- Short sells: a sell needs contracts held on that side.
- Workspace tabs, the Auto-trader, Post only and 1-tap: nothing behind them yet.
- A bottom-sheet ticket under 720 px: the ticket is the first widget there instead.
- Fill marks on the LIVE spot chart: fills are marked on the 5m, 15m and 1H bars, where the scale is the contract's
  price.

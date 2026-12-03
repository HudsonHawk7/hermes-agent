// The canvas's own stylesheet, laid over the shared desk theme on the host's --ui-* tokens. Text never uses the
// tertiary or quaternary ink: on the host's light card those fall under WCAG AA, so labels take the secondary ink
// and coloured words are mixed toward the primary ink (darker in light, lighter in dark) to keep their contrast.
// The sticky top bar lays the card tint over the host's opaque editor surface: --ui-bg-card alone is nearly
// transparent, and rows scrolling under the bar would show through its text.
export const CANVAS_CSS = `
.fdesk.kd{font-size:14px;line-height:1.45;--kd-up:color-mix(in srgb,var(--ui-green) 72%,var(--ui-text-primary));--kd-down:color-mix(in srgb,var(--ui-red) 78%,var(--ui-text-primary));--kd-amber:color-mix(in srgb,var(--ui-yellow) 70%,var(--ui-text-primary));--kd-accent:color-mix(in srgb,var(--ui-cyan) 72%,var(--ui-text-primary))}
.kd .kd-num{font-variant-numeric:tabular-nums}
.kd button:focus-visible,.kd input:focus-visible,.kd select:focus-visible{outline:2px solid var(--ui-cyan);outline-offset:1px}
.kd .up{color:var(--kd-up)}
.kd .down{color:var(--kd-down)}
.kd .fdesk-null{color:var(--kd-down)}
.kd-head{position:sticky;top:0;z-index:3;background-color:var(--ui-bg-editor,var(--ui-bg-elevated));background-image:linear-gradient(var(--ui-bg-card),var(--ui-bg-card));border-bottom:1px solid var(--ui-stroke-secondary)}
.kd-top{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;padding:10px 12px 6px}
.kd-top > *{min-width:0}
.kd-top h1{font-size:18px;font-weight:650;margin:0}
.kd-label{font-size:13px;color:var(--ui-text-secondary)}
.kd-owner{display:inline-flex;align-items:baseline;gap:6px}
.kd-owner b{font-size:15px;font-weight:650}
.kd-src{font-size:13px;color:var(--ui-text-secondary);min-width:0;overflow-wrap:anywhere}
.kd-spacer{flex:1 1 auto}
.kd-cash{display:inline-flex;align-items:baseline;gap:6px}
.kd-cash b{font-size:17px;font-weight:650;font-variant-numeric:tabular-nums}
.kd .fdesk-tag{font-size:13px;padding:3px 10px;color:var(--ui-text-secondary)}
.kd .fdesk-tag.paper{color:var(--kd-up)}
.kd .fdesk-tag.off{color:var(--kd-down)}
.kd-live{display:inline-flex;align-items:center;gap:8px;padding:3px 11px;border-radius:99px;border:1px solid var(--ui-stroke-secondary);font-size:13px;color:var(--ui-text-secondary);white-space:nowrap}
.kd-live b{font-size:13.5px;font-weight:650;color:var(--ui-text-primary)}
.kd-live .kd-clock{font-size:15px;font-weight:600;color:var(--ui-text-primary)}
.kd-live .dot{width:8px;height:8px;border-radius:50%;background:var(--ui-text-secondary)}
.kd-live.fresh{border-color:color-mix(in srgb,var(--ui-green) 50%,transparent)}
.kd-live.fresh .dot{background:var(--ui-green);animation:kd-pulse 2s ease-in-out infinite}
.kd-live.fresh b{color:var(--kd-up)}
.kd-live.stale{border-color:color-mix(in srgb,var(--ui-yellow) 60%,transparent)}
.kd-live.stale .dot{background:var(--ui-yellow)}
.kd-live.stale b{color:var(--kd-amber)}
@keyframes kd-pulse{0%,100%{opacity:1}50%{opacity:.35}}
.kd-lanes{font-size:13px;color:var(--ui-text-secondary)}
.kd-lane.amber{color:var(--kd-amber);font-weight:600}
.kd-page .kd-top{padding-left:max(12px,var(--titlebar-content-inset,0rem));padding-right:calc(var(--titlebar-tools-right,0.75rem) + var(--titlebar-tools-width,0px) + 0.75rem)}
.kd-pane .kd-top{padding-right:calc(var(--titlebar-tools-right,0.75rem) + var(--titlebar-tools-width,0px) + 0.75rem)}
.kd-mode{display:inline-flex;align-items:center;gap:6px}
.kd-modes{display:inline-flex;border:1px solid var(--ui-stroke-secondary);border-radius:8px;overflow:hidden}
.kd-mode-opt{border:0;background:transparent;padding:4px 12px;font-size:13.5px;color:var(--ui-text-secondary)}
.kd-mode-opt[aria-checked=true]{background:color-mix(in srgb,var(--ui-cyan) 16%,transparent);color:var(--ui-text-primary);font-weight:650}
.kd-mode-opt:disabled{cursor:not-allowed;color:var(--ui-text-secondary);text-decoration:line-through}
.kd-mode-error{font-size:13px}
.kd-mode-why{font-size:13px;color:var(--ui-text-secondary);max-width:22rem}
.kd-testdata{font-size:13px;font-weight:700;padding:2px 8px;border-radius:6px;color:var(--kd-amber);border:1px solid color-mix(in srgb,var(--ui-yellow) 55%,transparent)}
.kd-note{font-size:13.5px}
.kd .kd-stale-v{opacity:.55}
.kd .kd-old{color:var(--kd-amber);font-size:13px;font-weight:600}
.kd-srcline{margin:0 0 6px;font-size:13px;color:var(--ui-text-secondary)}
.kd-lag{margin:6px 0 0;font-size:13.5px;color:var(--kd-amber)}
.kd-wait{margin:6px 0 0;font-size:13px;color:var(--kd-amber)}
.kd-inuse{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 8px;margin:0 0 10px;font-size:13.5px;color:var(--ui-text-secondary)}
.kd-tdtag{margin-left:6px;font-size:13px;font-weight:650;color:var(--kd-amber)}
.kd-amber{margin:0;padding:6px 12px;font-size:14px;color:var(--kd-amber);background:color-mix(in srgb,var(--ui-yellow) 10%,transparent);border-top:1px solid color-mix(in srgb,var(--ui-yellow) 32%,transparent)}
.kd-status{margin:0;padding:4px 12px 8px;font-size:13px;color:var(--ui-text-secondary);display:flex;flex-wrap:wrap;gap:2px 12px}
.kd-setting{font-size:13px;color:var(--ui-text-secondary);font-family:var(--font-mono,ui-monospace,Consolas,monospace)}
.kd-bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:8px 12px}
.kd-bar-label{font-size:13.5px;font-weight:650;color:var(--ui-text-secondary)}
.kd-said{font-size:13px;color:var(--ui-text-primary,inherit);animation:kd-said-in .6s ease-out}
@keyframes kd-said-in{from{opacity:.35}to{opacity:1}}
@media (prefers-reduced-motion:reduce){.kd-said{animation:none}}
.kd-ghost{border:1px solid var(--ui-stroke-secondary);background:transparent;border-radius:8px;padding:5px 11px;font-size:13.5px;color:var(--ui-text-primary)}
.kd-ghost:hover{background:var(--ui-control-hover-background)}
.kd-ghost[aria-pressed=true],.kd-ghost[aria-expanded=true]{background:var(--ui-bg-card);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-cyan) 55%,transparent);font-weight:600}
.kd-link{border:0;background:transparent;padding:0;font-size:inherit;color:var(--kd-accent);text-decoration:underline}
.kd-menu{display:flex;flex-wrap:wrap;gap:6px;margin:0 12px 8px;padding:8px;border:1px solid var(--ui-stroke-secondary);border-radius:10px;background:var(--ui-bg-card)}
.kd-menu .fdesk-fine{margin:0}
.kd-stage{display:grid;grid-template-columns:minmax(0,1fr);gap:8px;padding:0 10px 14px}
.kd-canvas{display:grid;grid-template-columns:minmax(0,1fr);gap:8px;align-content:start;min-width:0}
.kd-dock{display:grid;gap:8px;align-content:start;min-width:0}
.kd-w{background:var(--ui-bg-card);border:1px solid var(--ui-stroke-secondary);border-radius:12px;min-width:0;display:flex;flex-direction:column}
.kd-w.dragging{opacity:.45}
.kd-w.drop{outline:2px dashed var(--ui-cyan);outline-offset:-3px}
.kd-w-head{display:flex;align-items:center;gap:6px;padding:5px 8px;border-bottom:1px solid var(--ui-stroke-secondary)}
.kd-w-head h2{flex:1;min-width:0;margin:0;font-size:14.5px;font-weight:650;color:var(--ui-text-primary);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kd-grip,.kd-wbtn{border:0;background:transparent;color:var(--ui-text-secondary);border-radius:6px;line-height:1;min-width:30px;height:30px;font-size:15px}
.kd-grip{cursor:grab}
.kd-grip:active{cursor:grabbing}
.kd-grip:hover,.kd-wbtn:hover{background:var(--ui-control-hover-background);color:var(--ui-text-primary)}
.kd-w-body{padding:10px 12px 12px;min-width:0}
.kd-w-body > .fdesk-card{border:0;background:transparent;padding:0;border-radius:0}
.kd-w{position:relative}
.kd-w.sized{height:var(--kd-h)}
.kd-w.sized .kd-w-body{flex:1;min-height:0;overflow:auto}
.kd-w.resizing{outline:2px dashed var(--ui-cyan);outline-offset:-3px}
.kd-resize{position:absolute;right:2px;bottom:2px;width:22px;height:22px;padding:0;border:0;border-radius:6px;background:transparent;color:var(--ui-text-secondary);font-size:13px;line-height:1;cursor:nwse-resize;touch-action:none}
.kd-resize:hover,.kd-resize:focus-visible{background:var(--ui-control-hover-background);color:var(--ui-text-primary)}
.kd-empty{padding:12px}
.kd-dock{order:-1}
.kd-w-note{flex:0 1 auto;min-width:0;font-size:13px;color:var(--ui-text-secondary);overflow-wrap:anywhere}
.kd-sr{position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
.kd-read-error{padding:6px 12px}
.kd-switching{margin:0;padding:6px 12px;font-size:14px;color:var(--kd-accent);border-top:1px solid var(--ui-stroke-secondary)}
@container fdesk (min-width: 720px){
.kd-canvas{grid-template-columns:repeat(12,minmax(0,1fr))}
.kd-w{grid-column:span var(--kd-span,12)}
.kd-w.expanded{grid-column:1/-1}
.kd-stage.with-dock{grid-template-columns:minmax(0,1fr) 340px}
.kd-dock{order:0}
}
@container fdesk (max-width: 719px){
.kd-stage:has(.kd-w.expanded) .kd-w:not(.expanded){display:none}
}
.kd .fdesk-card h2{font-size:14px;letter-spacing:0;text-transform:none;color:var(--ui-text-secondary)}
.kd .fdesk-fine{font-size:13px;color:var(--ui-text-secondary)}
.kd .fdesk-fine code{font-size:13px;color:var(--ui-text-secondary)}
.kd .fdesk-reading{color:var(--ui-text-secondary)}
.kd .fdesk-read{font-size:14.5px;color:var(--ui-text-secondary)}
.kd .fdesk-q .l,.kd .fdesk-kpi .l{font-size:13px;letter-spacing:0;text-transform:none;color:var(--ui-text-secondary)}
.kd .fdesk-q .s{font-size:13px;color:var(--ui-text-secondary)}
.kd .fdesk-kpi .v{font-size:20px;white-space:normal;overflow:visible;text-overflow:clip;overflow-wrap:anywhere}
.kd .fdesk-kpi .s{font-size:13px;color:var(--ui-text-secondary);margin-top:2px}
.kd .kd-kpis{grid-template-columns:repeat(2,minmax(0,1fr))}
.kd .kd-kpis .v{font-size:18px}
@container fdesk (min-width: 640px){
.kd .kd-kpis{grid-template-columns:repeat(4,minmax(0,1fr))}
}
.kd .fdesk-table{font-size:14px}
.kd .fdesk-table th{font-size:13px;letter-spacing:0;text-transform:none;color:var(--ui-text-secondary)}
.kd .fdesk-table td.why{color:var(--ui-text-secondary)}
.kd .fdesk-gate h3,.kd .fdesk-lockbox h3{font-size:13.5px;letter-spacing:0;text-transform:none}
.kd .fdesk-gate h3{color:var(--ui-text-secondary)}
.kd .fdesk-lockbox h3{color:var(--kd-down)}
.kd .fdesk-gate p,.kd .fdesk-facts,.kd .fdesk-setrow{font-size:14px}
.kd .fdesk-facts span{color:var(--ui-text-secondary)}
.kd .fdesk-src{font-size:13px;letter-spacing:0;text-transform:none;color:var(--ui-text-secondary)}
.kd .fdesk-badge{font-size:13px;letter-spacing:0;text-transform:none}
.kd .fdesk-badge.yes{color:var(--kd-up)}
.kd .fdesk-badge.no{color:var(--kd-down)}
.kd .fdesk-badge.open,.kd .fdesk-badge.rest{color:var(--kd-accent)}
.kd .fdesk-badge.part{color:var(--kd-amber)}
.kd .fdesk-badge.miss,.kd .fdesk-badge.closed{color:var(--ui-text-secondary)}
.kd .fdesk-not-pick{font-size:13px;letter-spacing:0;text-transform:none;color:var(--kd-amber)}
.kd .fdesk-form label,.kd .fdesk-rule-grid label,.kd .fdesk-static{font-size:13px;color:var(--ui-text-secondary)}
.kd .fdesk-form input,.kd .fdesk-form select,.kd .fdesk-rule-grid input,.kd .fdesk-rule-grid select,.kd .fdesk-search{font-size:15px;font-variant-numeric:tabular-nums}
.kd input::placeholder{color:var(--ui-text-secondary)}
.kd .fdesk-btn{font-size:13.5px;padding:7px 12px}
.kd .fdesk-btn.primary{color:var(--kd-accent)}
.kd .fdesk-btn.stub{color:var(--ui-text-secondary)}
.kd .fdesk-btn:disabled{color:var(--kd-down)}
.kd .fdesk-btn.primary:disabled{color:var(--ui-text-secondary)}
.kd .fdesk-chip{font-size:13px;color:var(--ui-text-secondary)}
.kd .fdesk-px .no,.kd .fdesk-row .meta,.kd .fdesk-status,.kd .fdesk-tabs button{font-size:13px}
.kd .fdesk-switch button{font-size:13px}
.kd .fdesk-switch button.on{color:var(--kd-up)}
.kd .fdesk-switch button.off{color:var(--kd-down)}
.kd-mcell{white-space:normal}
.kd-open-row{cursor:pointer}
.kd-open-row:hover td{background:var(--ui-row-hover-background)}
.kd-open-market{display:inline-flex;flex-direction:column;align-items:flex-start;gap:1px;border:0;background:transparent;padding:0;text-align:left;font-size:13px;color:var(--ui-cyan)}
.kd-open-market:hover .kd-mwords{text-decoration:underline}
.kd-live-missing{margin:8px 0;font-size:13.5px;font-weight:600;color:var(--ui-text-primary)}
.kd-mwords{display:block;font-weight:600;color:var(--ui-text-primary);overflow-wrap:anywhere}
.kd-mticker{display:block;font-size:13px;color:var(--ui-text-secondary);overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.kd-ticket .kd-tk-market{margin:0;font-size:16px;font-weight:650;color:var(--ui-text-primary)}
.kd-ticket .kd-tk-ticker{margin:2px 0 10px}
.kd-tk-sides{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:10px}
.kd-tk-side{display:flex;flex-direction:column;align-items:flex-start;gap:2px;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:10px;padding:8px 12px;color:var(--ui-text-primary);text-align:left;min-width:0}
.kd-tk-side .l{font-size:13px;color:var(--ui-text-secondary)}
.kd-tk-side .v{font-size:22px;font-weight:650}
.kd-tk-side[aria-pressed=true]{border-color:color-mix(in srgb,var(--ui-cyan) 60%,transparent);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-cyan) 40%,transparent)}
.kd-tk-fields{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.kd-tk-fields label{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--ui-text-secondary)}
.kd-tk-fields input{font-size:15px;font-variant-numeric:tabular-nums;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:8px;padding:6px 8px;color:var(--ui-text-primary);min-width:0}
.kd-money{margin:10px 0;padding:8px 12px;background:var(--ui-bg-elevated);border-radius:10px;font-size:14.5px;font-variant-numeric:tabular-nums}
.kd-money p{margin:2px 0}
.kd-ticket .kd-add{width:100%;font-size:15px;padding:9px 12px}
.kd-write-error{margin:6px 0 0}
.kd-tk-pos-title,.kd-even h3,.kd-last5 h3{margin:14px 0 6px;font-size:14px;font-weight:650;color:var(--ui-text-secondary)}
.kd-position p{margin:2px 0;font-size:14px}
.kd-position-rows{list-style:none;margin:6px 0 0;padding:0;display:grid;gap:6px}
.kd-position-rows li{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;font-size:14px}
.kd-close{display:inline-flex;flex-wrap:wrap;align-items:center;gap:6px}
.kd-row-error{font-size:13px}
.kd-book-market{margin:0 0 8px}
.kd-book-note{margin:8px 0;font-size:14px;color:var(--kd-amber)}
.kd-book-set{margin:6px 0 0;min-height:1em;font-size:13.5px;color:var(--kd-accent)}
.kd-nofresh{grid-column:span 2;font-size:14px;font-weight:600;color:var(--kd-amber)}
.kd-result{grid-column:span 2}
.kd-list-say{margin:4px 0}
.kd-mark-key{margin:6px 0 0}
.kd-book-bar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;margin:12px 0 6px}
.kd-book-tabs{display:flex;flex-wrap:wrap;gap:2px}
.kd-book-tabs button{border:0;background:transparent;border-radius:8px;padding:6px 10px;font-size:14px;color:var(--ui-text-secondary)}
.kd-book-tabs button[aria-selected=true]{color:var(--ui-text-primary);font-weight:650;box-shadow:inset 0 -2px 0 var(--ui-cyan)}
.kd-count{font-size:13px;color:var(--ui-text-secondary)}
.kd-totals{margin:8px 0 0;font-size:14px}
.kd-about{margin-top:12px}
.kd-about summary{font-size:14px;color:var(--ui-text-secondary);cursor:pointer}
.kd-review-name{margin:0 0 8px;font-size:15px;font-weight:650}
.kd-facts{margin:0;display:grid;gap:6px}
.kd-facts div{display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 8px}
.kd-facts dt{font-size:13px;color:var(--ui-text-secondary)}
.kd-facts dd{margin:0;font-size:14.5px;font-weight:600}
.kd-even p{margin:4px 0;font-size:14px}
.kd-last5-list{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px}
.kd-last5-list li{background:var(--ui-bg-elevated);border-radius:8px;padding:4px 8px;font-size:13.5px}
.kd-series{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px}
.kd-event{display:flex;align-items:center;gap:8px;margin-bottom:10px;font-size:13px;color:var(--ui-text-secondary)}
.kd-event select{flex:1;min-width:0;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:8px;padding:5px 8px;font-size:14px;color:var(--ui-text-primary)}
.kd-mhead{display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:8px 16px}
.kd-mname{min-width:0;flex:1 1 14rem}
.kd-mtitle{font-size:16px;font-weight:650}
.kd-msub{font-size:14px;color:var(--ui-text-secondary);margin-top:2px}
.kd-mtick{font-size:13px;color:var(--ui-text-secondary);margin-top:2px;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.kd-beat{text-align:right;flex:0 0 auto}
.kd-beat .l{font-size:13px;color:var(--ui-text-secondary)}
.kd-beat .l b{color:var(--ui-text-primary);font-size:14px}
.kd-beat .spot{font-size:24px;font-weight:650;margin-top:1px;border-radius:4px}
.kd-beat .diff{font-size:14px;font-weight:600}
.kd-quotes{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:10px 0 8px}
.kd-qbtn{display:flex;flex-direction:column;align-items:flex-start;text-align:left;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:10px;padding:8px 12px;color:var(--ui-text-primary);min-width:0}
.kd-qbtn[aria-pressed=true]{border-color:color-mix(in srgb,var(--ui-cyan) 60%,transparent);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-cyan) 40%,transparent)}
.kd-qbtn .l{font-size:13px;color:var(--ui-text-secondary)}
.kd-qbtn .v{font-size:26px;font-weight:650;border-radius:4px}
.kd-qbtn.yes .v{color:var(--kd-accent)}
.kd-qbtn .s{font-size:13px;color:var(--ui-text-secondary)}
.kd-chartbox{margin:4px 0 10px}
.kd-chart{background:var(--ui-bg-elevated);border-radius:10px;overflow:hidden}
.kd-chart svg{display:block;max-width:100%;height:auto}
.kd-chart-empty{padding:24px 12px;background:var(--ui-bg-elevated);border-radius:10px;margin:0}
.kd-dot{animation:kd-pulse 2s ease-in-out infinite}
.kd-ranges{display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin-top:6px}
.kd-ranges button{border:0;background:transparent;border-radius:6px;padding:4px 10px;font-size:13.5px;color:var(--ui-text-secondary)}
.kd-ranges button[aria-pressed=true]{background:color-mix(in srgb,var(--ui-cyan) 16%,transparent);color:var(--ui-text-primary);font-weight:650}
.kd-ranges .note{margin-left:auto;font-size:13px;color:var(--ui-text-secondary)}
.kd-list-head{display:grid;grid-template-columns:minmax(0,1fr) 5.5rem 5.5rem;gap:8px;padding:6px 10px 4px;font-size:13px;color:var(--ui-text-secondary)}
.kd-list-head span:not(:first-child){text-align:right}
.kd .fdesk-row.kd-strike{grid-template-columns:minmax(0,1fr) 5.5rem 5.5rem;gap:2px 8px;align-items:center;margin-bottom:2px;padding:7px 10px;color:var(--ui-text-primary)}
.kd .fdesk-row.kd-strike .title{font-size:14.5px;font-weight:600;display:block}
.kd .fdesk-row.kd-strike .meta{font-size:13px;color:var(--ui-text-secondary);display:block;margin-top:1px}
.kd .fdesk-row.kd-strike.on{box-shadow:inset 3px 0 0 var(--ui-cyan),inset 0 0 0 1px color-mix(in srgb,var(--ui-cyan) 45%,transparent)}
.kd-sname{min-width:0}
.kd-px{text-align:right;font-size:15.5px;font-weight:650;white-space:nowrap;border-radius:4px}
.kd-more{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-top:6px}
.kd-more .fdesk-fine{margin:0}
.kd-settled h3{font-size:14.5px;font-weight:650;margin:16px 0 6px}
.kd-side{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:8px}
.kd-side button{border:1px solid var(--ui-stroke-secondary);background:transparent;border-radius:8px;padding:6px 8px;font-size:14px;font-weight:650;color:var(--ui-text-secondary)}
.kd-side button[aria-pressed=true]{color:var(--ui-text-primary);background:color-mix(in srgb,var(--ui-cyan) 14%,transparent);border-color:color-mix(in srgb,var(--ui-cyan) 55%,transparent)}
.kd-lad-head,.kd-lev{display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px;padding:0 8px}
.kd-lad-head{font-size:13px;color:var(--ui-text-secondary);padding-bottom:4px}
.kd-lad-head span:not(:first-child),.kd-lev span:nth-child(n+3){text-align:right}
.kd-asks{display:flex;flex-direction:column-reverse}
.kd-bids{display:flex;flex-direction:column}
.kd-lev{position:relative;width:100%;min-height:27px;align-items:center;border:0;background:transparent;border-radius:4px;font-size:14.5px;text-align:left;color:var(--ui-text-primary)}
.kd-lev:hover{background:var(--ui-row-hover-background)}
.kd-lev:disabled{cursor:default}
.kd-lev span{position:relative;z-index:1}
.kd-lev .bar{position:absolute;top:2px;bottom:2px;right:0;border-radius:3px;z-index:0}
.kd-lev.ask .bar{background:color-mix(in srgb,var(--ui-red) 17%,transparent)}
.kd-lev.bid .bar{background:color-mix(in srgb,var(--ui-green) 17%,transparent)}
.kd-lev.ask span:nth-child(2){color:var(--kd-down);font-weight:650}
.kd-lev.bid span:nth-child(2){color:var(--kd-up);font-weight:650}
.kd-spread{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 8px;margin:4px 0;padding:5px 8px;background:var(--ui-bg-elevated);border-radius:6px;font-size:13px;color:var(--ui-text-secondary)}
.kd-spread b{color:var(--ui-text-primary);font-size:14px}
@container fdesk (max-width: 719px){
.kd-asks .kd-lev:nth-child(n+6),.kd-bids .kd-lev:nth-child(n+6){display:none}
}
.kd-mtitle-row{display:flex;align-items:center;gap:6px}
.kd-pinbox{display:inline-flex;flex-wrap:wrap;align-items:center;gap:4px;vertical-align:middle}
.kd-pin{border:1px solid transparent;background:transparent;border-radius:6px;min-width:30px;height:30px;padding:0 6px;font-size:16px;line-height:1;color:var(--ui-text-secondary)}
.kd-pin:hover{background:var(--ui-control-hover-background);color:var(--ui-text-primary)}
.kd-pin.on{color:var(--kd-amber)}
.kd-pin-error{font-size:13px}
.kd-strike-wrap{display:flex;align-items:center;gap:4px;margin-bottom:2px}
.kd-strike-wrap > .kd-strike{flex:1;min-width:0;margin-bottom:0}
.kd-list-head{padding-right:44px}
.kd-kalshi-search{margin:0 0 10px}
.kd-search-say,.kd-search-note{margin:6px 0 0}
.kd-search-error{margin:6px 0 0;font-size:14px}
.kd-found-list{list-style:none;margin:6px 0 0;padding:0;display:grid;gap:2px;max-height:360px;overflow:auto}
.kd-found{display:flex;align-items:center;gap:4px}
.kd-found-open{flex:1;min-width:0;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:2px 8px;border:0;background:transparent;border-radius:8px;padding:6px 8px;text-align:left;color:var(--ui-text-primary)}
.kd-found-open:hover{background:var(--ui-row-hover-background)}
.kd-found-open .title{display:block;font-size:14.5px;font-weight:600;overflow-wrap:anywhere}
.kd-found-open .meta{display:block;font-size:13px;color:var(--ui-text-secondary);overflow-wrap:anywhere}
.kd-found-px{font-size:14px;font-weight:650;white-space:nowrap}
.kd-tk-actions{margin:0 0 10px}
.kd-tk-action{display:inline-flex}
.kd-sell-off,.kd-sell-room{margin:4px 0 0}
.kd-oversold{font-size:14px}
.kd-pf-mode{margin:0 0 8px;font-size:13.5px;color:var(--ui-text-secondary)}
.kd-pf-label{font-size:15px;font-weight:650;color:var(--ui-text-primary)}
.kd .kd-pf-summary{grid-template-columns:repeat(2,minmax(0,1fr))}
@container fdesk (min-width: 640px){
.kd .kd-pf-summary{grid-template-columns:repeat(3,minmax(0,1fr))}
}
.kd-pf-note{margin:6px 0 0}
.kd-pf-filter{margin:0 0 8px;width:100%}
.kd-pf-acts{white-space:nowrap}
.kd-pf-acts > *{margin-right:4px}
.kd-order-groups{display:grid;gap:12px}
.kd-order-head{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;margin:0 0 4px}
.kd-order-what b{display:block;font-size:14px}
.kd-order-note{display:block;color:var(--kd-amber)}
.kd-edit{width:5.5rem;font-size:14.5px;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:6px;padding:4px 6px;color:var(--ui-text-primary)}
.kd-save{padding:4px 10px}
.kd-cancel{color:var(--kd-down)}
.kd-cancel-all{display:inline-flex;flex-wrap:wrap;align-items:center;gap:6px}
.kd-confirm{display:inline-flex;flex-wrap:wrap;align-items:center;gap:6px;font-size:14px;color:var(--ui-text-primary)}
.kd-rail-title{margin:0 0 6px;font-size:14px;font-weight:650;color:var(--ui-text-secondary)}
.kd-rail-title:not(:first-child){margin-top:14px}
.kd-rail-list{list-style:none;margin:0;padding:0;display:grid;gap:2px}
.kd-rail-row{display:flex;align-items:center;gap:4px}
.kd-rail-open{flex:1;min-width:0;display:flex;flex-direction:column;align-items:flex-start;gap:1px;border:0;background:transparent;border-radius:8px;padding:6px 8px;text-align:left;color:var(--ui-text-primary)}
.kd-rail-open:hover{background:var(--ui-row-hover-background)}
.kd-rail-name{font-size:14px;font-weight:600;overflow-wrap:anywhere}
.kd-rail-meta{font-size:13px;color:var(--ui-text-secondary)}
.kd-rail-move{font-size:13px;font-weight:600;color:var(--ui-text-secondary)}
.kd-rail-move.up{color:var(--kd-up)}
.kd-rail-move.down{color:var(--kd-down)}
.kd-rail-empty,.kd-rail-fine{margin:4px 0 0}
@keyframes kd-up-0{from{background:color-mix(in srgb,var(--ui-green) 38%,transparent)}to{background:transparent}}
@keyframes kd-up-1{from{background:color-mix(in srgb,var(--ui-green) 38%,transparent)}to{background:transparent}}
@keyframes kd-down-0{from{background:color-mix(in srgb,var(--ui-red) 38%,transparent)}to{background:transparent}}
@keyframes kd-down-1{from{background:color-mix(in srgb,var(--ui-red) 38%,transparent)}to{background:transparent}}
.kd-fx-up-0{animation:kd-up-0 .9s ease-out}
.kd-fx-up-1{animation:kd-up-1 .9s ease-out}
.kd-fx-down-0{animation:kd-down-0 .9s ease-out}
.kd-fx-down-1{animation:kd-down-1 .9s ease-out}
@media (prefers-reduced-motion: reduce){
.kd-live.fresh .dot,.kd-dot{animation:none}
}
.kd-acct{display:flex;flex-direction:column;gap:10px;min-width:0;overflow-wrap:anywhere}
.kd-acct h4{margin:0 0 6px;font-size:14.5px;font-weight:650;color:var(--ui-text-primary)}
.kd-acct-steps{margin:0;padding-left:1.4em;display:flex;flex-direction:column;gap:14px}
.kd-acct-step{min-width:0}
.kd-acct-row,.kd-acct-envs,.kd-acct-confirm{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.kd-acct-confirm p{flex-basis:100%;margin:0;font-size:14px}
.kd .kd-acct-btn,.kd-acct-env,.kd-acct-link{min-height:44px;min-width:44px;box-sizing:border-box;font-size:14px}
.kd-acct-env{border:1px solid var(--ui-stroke-secondary);background:transparent;border-radius:8px;padding:6px 14px;color:var(--ui-text-secondary)}
.kd-acct-env[aria-checked=true]{background:color-mix(in srgb,var(--ui-cyan) 16%,transparent);color:var(--ui-text-primary);font-weight:650}
.kd-acct-link{display:inline-flex;align-items:center;color:var(--kd-accent);text-decoration:underline}
.kd-acct-label{font-size:13.5px;color:var(--ui-text-secondary)}
.kd-acct-input{min-height:44px;box-sizing:border-box;max-width:100%;flex:1 1 12rem;font-size:15px;padding:6px 10px;border:1px solid var(--ui-stroke-secondary);border-radius:8px;background:transparent;color:var(--ui-text-primary)}
.kd-acct-money{flex:0 1 7rem}
.kd-acct-pem{display:block;width:100%;box-sizing:border-box;margin:4px 0 8px;font-size:13.5px;line-height:1.4;font-family:ui-monospace,Consolas,monospace;padding:8px;border:1px solid var(--ui-stroke-secondary);border-radius:8px;background:transparent;color:var(--ui-text-primary);resize:vertical}
.kd-acct-fp{font-family:ui-monospace,Consolas,monospace;font-size:13.5px;word-break:break-all}
.kd-acct-paste{margin:8px 0 4px;font-size:14px;color:var(--ui-text-primary)}
.kd-acct-ok{margin:0;color:var(--kd-up);font-size:14px}
.kd-acct-said{margin:0;color:var(--kd-amber);font-size:14px}
.kd-acct-send{margin:0;font-size:14px;color:var(--ui-text-secondary)}
.kd-acct-danger{color:var(--kd-down)}
.kd textarea:focus-visible,.kd a:focus-visible{outline:2px solid var(--ui-cyan);outline-offset:1px}
`

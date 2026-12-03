// One stylesheet for the HermesForce desk panes (the Kalshi desk now, the Banking Clan desk next), drawn from
// The approved mockups (kalshi-desk-mockup/kalshi-desk.html, banking-clan-mockup/banking-clan.html) on the
// Desktop host's own theme tokens (--ui-*), so a desk follows the GM's light or dark theme and never carries a
// palette of its own. Dock-first: one column at the 380 px dock, the mockup's two columns from 640 px of pane
// width up (a container query on the desk root, not the window; the host caps a side zone near 675 px on an
// 1800 px window, so the two columns arrive well inside what the GM can drag). The mockup's tokens map as: bg/chrome → the
// host surface, card → --ui-bg-card, elevated → --ui-bg-elevated, stroke → --ui-stroke-secondary, text..text4 →
// --ui-text-primary..quaternary, cyan/green/red/amber → --ui-cyan/green/red/yellow.
export const DESK_CSS = `
.fdesk{container-type:inline-size;container-name:fdesk;height:100%;overflow:auto;scrollbar-gutter:stable;color:var(--ui-text-primary);font-size:13px;line-height:1.4;box-sizing:border-box}
.fdesk *,.fdesk *::before,.fdesk *::after{box-sizing:border-box}
.fdesk button,.fdesk input,.fdesk select{font:inherit;color:inherit}
.fdesk button{cursor:pointer}
.fdesk button:disabled{cursor:not-allowed}
.fdesk p{margin:0}
.fdesk-top{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:10px 12px 0}
.fdesk-top h1{font-size:15px;font-weight:600;margin:0}
.fdesk-tag{font-size:11px;padding:2px 8px;border-radius:99px;border:1px solid var(--ui-stroke-secondary);color:var(--ui-text-tertiary);white-space:nowrap}
.fdesk-tag.paper{color:var(--ui-green);border-color:color-mix(in srgb,var(--ui-green) 45%,transparent);background:color-mix(in srgb,var(--ui-green) 12%,transparent)}
.fdesk-tag.off{color:var(--ui-red);border-color:color-mix(in srgb,var(--ui-red) 45%,transparent);background:color-mix(in srgb,var(--ui-red) 10%,transparent)}
.fdesk-status{display:flex;flex-direction:column;gap:2px;padding:6px 12px;color:var(--ui-text-tertiary);font-size:12px;border-bottom:1px solid var(--ui-stroke-secondary)}
.fdesk-status .line{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fdesk-status b{color:var(--ui-text-secondary);font-weight:600}
.fdesk-tabs{display:flex;flex-wrap:wrap;gap:2px;padding:8px 10px 0}
.fdesk-tabs button{border:0;background:transparent;color:var(--ui-text-tertiary);font-size:12px;padding:6px 8px;border-radius:8px 8px 0 0;white-space:nowrap}
.fdesk-tabs button:hover{color:var(--ui-text-secondary);background:var(--ui-control-hover-background)}
.fdesk-tabs button[aria-current=page]{color:var(--ui-text-primary);background:var(--ui-bg-card);box-shadow:inset 0 0 0 1px var(--ui-stroke-secondary)}
.fdesk-body{padding:10px 12px 14px}
.fdesk-grid{display:grid;grid-template-columns:1fr;gap:10px}
.fdesk-card{background:var(--ui-bg-card);border:1px solid var(--ui-stroke-secondary);border-radius:12px;padding:12px 14px;min-width:0}
.fdesk-card h2{font-size:11px;letter-spacing:.07em;text-transform:uppercase;color:var(--ui-text-tertiary);margin:0 0 10px;font-weight:600}
.fdesk-card h3{font-size:15px;font-weight:650;margin:0 0 4px}
.fdesk-grid .kalshi-quote-card{order:-1}
.fdesk-search{width:100%;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:8px;padding:7px 10px;font-size:13px;margin-bottom:8px}
.fdesk-search:focus{outline:none;box-shadow:inset 0 0 0 1px var(--ui-cyan)}
.fdesk-row{width:100%;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 12px;text-align:left;background:transparent;border:1px solid transparent;border-radius:10px;padding:8px 10px;margin-bottom:4px}
.fdesk-row:hover{background:var(--ui-row-hover-background)}
.fdesk-row.on{background:color-mix(in srgb,var(--ui-cyan) 10%,transparent);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-cyan) 45%,transparent)}
.fdesk-row .title{font-size:13px;font-weight:600;overflow-wrap:anywhere}
.fdesk-row .meta{font-size:12px;color:var(--ui-text-tertiary);margin-top:2px;overflow-wrap:anywhere}
.fdesk-px{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.fdesk-px .yes{color:var(--ui-cyan);font-weight:650;font-size:14px}
.fdesk-px .no{color:var(--ui-text-secondary);font-size:12px}
.fdesk-badge{display:inline-block;font-size:10px;letter-spacing:.04em;text-transform:uppercase;padding:1px 6px;border-radius:99px;margin-right:6px;vertical-align:middle;white-space:nowrap}
.fdesk-badge.open,.fdesk-badge.rest{color:var(--ui-cyan);background:color-mix(in srgb,var(--ui-cyan) 14%,transparent)}
.fdesk-badge.no{color:var(--ui-red);background:color-mix(in srgb,var(--ui-red) 12%,transparent)}
.fdesk-badge.yes{color:var(--ui-green);background:color-mix(in srgb,var(--ui-green) 14%,transparent)}
.fdesk-badge.part{color:var(--ui-yellow);background:color-mix(in srgb,var(--ui-yellow) 14%,transparent)}
.fdesk-badge.miss,.fdesk-badge.closed{color:var(--ui-text-tertiary);background:var(--ui-bg-tertiary)}
.fdesk-quote{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:8px 0 12px}
.fdesk-q{background:var(--ui-bg-elevated);border-radius:10px;padding:10px 12px;min-width:0}
.fdesk-q .l{font-size:11px;color:var(--ui-text-tertiary);letter-spacing:.04em;text-transform:uppercase}
.fdesk-q .v{font-size:26px;font-weight:650;margin-top:2px;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.fdesk-q .s{font-size:12px;color:var(--ui-text-tertiary);margin-top:2px}
.fdesk-q.yes .v{color:var(--ui-cyan)}
.fdesk-facts{display:grid;gap:6px;font-size:13px;color:var(--ui-text-secondary);margin-bottom:12px}
.fdesk-facts div{display:flex;justify-content:space-between;gap:12px;border-bottom:1px solid var(--ui-stroke-secondary);padding-bottom:6px}
.fdesk-facts span{color:var(--ui-text-tertiary)}
.fdesk-facts b{font-weight:600;text-align:right;overflow-wrap:anywhere}
.fdesk-facts.stack div{flex-direction:column;align-items:flex-start;gap:3px;min-width:0}
.fdesk-facts.stack b{text-align:left;overflow-wrap:anywhere;font-weight:500}
.fdesk-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.fdesk-btn{border:1px solid var(--ui-stroke-secondary);background:var(--ui-bg-elevated);border-radius:8px;padding:6px 10px;font-size:12px;color:var(--ui-text-primary)}
.fdesk-btn:hover{background:var(--ui-control-hover-background)}
.fdesk-btn.primary{border-color:color-mix(in srgb,var(--ui-cyan) 50%,transparent);color:var(--ui-cyan)}
.fdesk-btn.stub{color:var(--ui-text-tertiary)}
.fdesk-btn.primary{font-weight:600}
.fdesk-btn:disabled{opacity:1;color:var(--ui-red);font-weight:600;border-color:color-mix(in srgb,var(--ui-red) 50%,transparent);background:color-mix(in srgb,var(--ui-red) 8%,var(--ui-bg-elevated))}
.fdesk-form input,.fdesk-form select,.fdesk-rule-grid input,.fdesk-rule-grid select{color:var(--ui-text-primary)}
.fdesk input::placeholder{color:var(--ui-text-quaternary)}
.fdesk-fine{margin:8px 0 0;font-size:11px;color:var(--ui-text-tertiary);line-height:1.4}
.fdesk-fine code{font-family:var(--font-mono,ui-monospace,Consolas,monospace);font-size:10px;color:var(--ui-text-tertiary)}
.fdesk-read{font-size:14px;line-height:1.45;color:var(--ui-text-secondary)}
.fdesk-not-pick{display:inline-block;margin-bottom:8px;font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ui-yellow);border:1px solid color-mix(in srgb,var(--ui-yellow) 40%,transparent);padding:2px 8px;border-radius:99px}
.fdesk-path{display:flex;gap:6px;margin-top:12px;flex-wrap:wrap}
.fdesk-chip{flex:1 1 54px;background:var(--ui-bg-elevated);border-radius:8px;padding:8px 4px;font-size:11px;text-align:center;color:var(--ui-text-secondary);white-space:nowrap}
.fdesk-chip b{display:block;font-size:13px;margin-bottom:2px}
.fdesk-chart{width:100%;height:auto;background:var(--ui-bg-elevated);border-radius:10px;display:block}
.fdesk-kpis{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-bottom:12px}
.fdesk-kpi{background:var(--ui-bg-elevated);border-radius:10px;padding:10px 12px;min-width:0}
.fdesk-kpi .l{font-size:11px;color:var(--ui-text-tertiary)}
.fdesk-kpi .v{font-size:20px;font-weight:650;margin-top:2px;font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fdesk-kpis.two{grid-template-columns:repeat(2,minmax(0,1fr))}
.fdesk-kpis.two .v{font-size:18px}
.fdesk .up{color:var(--ui-green)}
.fdesk .down{color:var(--ui-red)}
.fdesk-table-wrap{overflow-x:auto;margin-bottom:4px}
.fdesk-table{width:100%;border-collapse:collapse;font-size:12px}
.fdesk-table th,.fdesk-table td{text-align:left;padding:6px 5px;border-bottom:1px solid var(--ui-stroke-secondary);font-variant-numeric:tabular-nums;white-space:nowrap;vertical-align:top}
.fdesk-table td.why{white-space:normal;min-width:7rem;color:var(--ui-text-secondary)}
.fdesk-table td.why .dock-only{display:block}
.fdesk-table td.contract{white-space:normal;overflow-wrap:anywhere;max-width:6rem}
.fdesk-table th{color:var(--ui-text-quaternary);font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase}
.fdesk .dock-hide{display:none}
.fdesk .dock-only{display:block}
.fdesk-kpis.five{grid-template-columns:repeat(3,minmax(0,1fr))}
.fdesk-kpis.five .v{font-size:18px}
.fdesk-form{display:flex;flex-wrap:wrap;gap:8px;align-items:end;margin-top:12px}
.fdesk-form label{display:flex;flex-direction:column;gap:4px;font-size:11px;color:var(--ui-text-tertiary)}
.fdesk-form input,.fdesk-form select{background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:8px;padding:6px 8px;font-size:13px;width:6.5rem}
.fdesk-null{color:var(--ui-red);margin:6px 0}
.fdesk-reading{color:var(--ui-text-tertiary);margin:6px 0}
.fdesk-setrow{display:flex;justify-content:space-between;gap:12px;font-size:13px;padding:6px 0;border-bottom:1px solid var(--ui-stroke-secondary)}
.fdesk-setrow b{font-weight:600;text-align:right;overflow-wrap:anywhere}
.fdesk-gates{margin-top:14px;display:grid;grid-template-columns:1fr;gap:10px}
.fdesk-gate{background:var(--ui-bg-elevated);border-radius:10px;padding:10px 12px}
.fdesk-gate h3{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ui-text-quaternary);margin:0 0 6px;font-weight:600}
.fdesk-gate p{font-size:13px;color:var(--ui-text-secondary);line-height:1.4}
.fdesk-rule-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px 10px}
.fdesk-rule-grid label,.fdesk-static{display:flex;flex-direction:column;gap:4px;font-size:11px;color:var(--ui-text-tertiary);min-width:0}
.fdesk-rule-grid input,.fdesk-rule-grid select{background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:8px;padding:6px 8px;font-size:13px;width:100%}
.fdesk-static-value{color:var(--ui-text-primary);font-weight:600;font-size:13px;padding-top:6px}
.fdesk-switch{display:flex;align-items:center;justify-content:space-between;margin-top:10px;padding:8px 10px;background:var(--ui-bg-elevated);border-radius:10px;font-size:13px}
.fdesk-switch button{border:0;border-radius:99px;padding:4px 12px;font-size:12px;font-weight:650}
.fdesk-switch button.on{background:color-mix(in srgb,var(--ui-green) 18%,transparent);color:var(--ui-green);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-green) 45%,transparent)}
.fdesk-switch button.off{background:color-mix(in srgb,var(--ui-red) 12%,transparent);color:var(--ui-red);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-red) 40%,transparent)}
.fdesk-lockbox{margin-top:10px;border:1px solid color-mix(in srgb,var(--ui-red) 40%,transparent);background:color-mix(in srgb,var(--ui-red) 6%,transparent);border-radius:10px;padding:10px 12px}
.fdesk-lockbox h3{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ui-red);margin:0 0 6px;font-weight:600}
.fdesk-amount{font-size:28px;font-weight:650;margin:8px 0 4px;font-variant-numeric:tabular-nums}
.fdesk-modal{background:var(--ui-bg-card);border:1px solid var(--ui-stroke-secondary);border-radius:14px;padding:16px;margin:10px auto 0;box-shadow:0 12px 36px rgba(0,0,0,.18)}
.fdesk-lockbox .fdesk-modal{margin-top:12px;box-shadow:none}
.kalshi-fees{margin-bottom:8px}
.fdesk-modal h3{font-size:16px;font-weight:650;margin:0 0 4px}
.fdesk-src{display:block;font-size:10px;letter-spacing:.04em;text-transform:uppercase;color:var(--ui-text-quaternary);margin-top:2px}
.fdesk-list{margin:0;padding-left:1.1rem;color:var(--ui-text-secondary)}
@container fdesk (min-width: 640px){
.fdesk-grid{grid-template-columns:1.35fr .85fr}
.fdesk-grid.even{grid-template-columns:1fr 1fr}
.fdesk-grid.opening{grid-template-columns:.92fr 1.08fr}
.fdesk-kpis{grid-template-columns:repeat(4,minmax(0,1fr))}
.fdesk-kpis.five{grid-template-columns:repeat(5,minmax(0,1fr))}
.fdesk-kpis.five .v{font-size:20px}
.fdesk-kpis.two{grid-template-columns:repeat(2,minmax(0,1fr))}
.fdesk-gates{grid-template-columns:1.2fr .8fr}
.fdesk-modal{max-width:34rem}
.fdesk-tabs{gap:4px;padding:8px 12px 0}
.fdesk-tabs button{font-size:13px;padding:7px 10px}
.fdesk-grid .kalshi-quote-card{order:0}
.fdesk .dock-hide{display:table-cell}
.fdesk .dock-only,.fdesk-table td.why .dock-only{display:none}
.fdesk-table td.contract{white-space:nowrap;max-width:none}
}
`

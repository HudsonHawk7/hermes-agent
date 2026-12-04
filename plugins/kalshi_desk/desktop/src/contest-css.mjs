// The Contest widget's stylesheet. Its own module so build.mjs can raise its sizes on the phone with the desk's.
export const CONTEST_CSS = `
.kd-cup{container-type:inline-size;font-size:14px}
.kd-cup h3{margin:12px 0 6px;font-size:14px;font-weight:650}
.kd-cup p{margin:6px 0}
.kd-cup .kd-cup-fine{font-size:13px;color:var(--ui-text-secondary)}
.kd-cup .kd-cup-red{color:var(--kd-down)}
.kd-cup .kd-cup-amber{color:var(--kd-amber)}
.kd-cup .kd-cup-ok{color:var(--kd-up)}
.kd-cup .kd-cup-dim{opacity:.55}
.kd-cup-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 14px}
.kd-cup-clock{font-size:16px;font-weight:650;font-variant-numeric:tabular-nums}
.kd-cup-bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:8px 0}
.kd-cup-tabs{display:flex;flex-wrap:wrap;gap:2px;margin:10px 0 6px}
.kd-cup-tabs button{border:0;background:transparent;border-radius:8px;padding:6px 10px;font-size:14px;color:var(--ui-text-secondary)}
.kd-cup-tabs button[aria-selected=true]{color:var(--ui-text-primary);font-weight:650;box-shadow:inset 0 -2px 0 var(--ui-cyan)}
.kd-cup-wrap{overflow-x:auto}
.kd-cup-table{width:100%;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums}
.kd-cup-table th,.kd-cup-table td{padding:5px 8px;text-align:left;vertical-align:top;border-bottom:1px solid var(--ui-stroke-secondary)}
.kd-cup-table th{font-size:13px;font-weight:500;color:var(--ui-text-secondary)}
.kd-cup-table th button{border:0;background:transparent;padding:0;font-size:13px;color:inherit;text-align:left}
.kd-cup-table th[aria-sort=ascending] button,.kd-cup-table th[aria-sort=descending] button{color:var(--ui-text-primary);font-weight:650}
.kd-cup-table tr.mine{background:var(--ui-bg-card)}
.kd-cup-table tr.comparison td{border-top:1px dashed var(--ui-stroke-secondary)}
.kd-cup-tag{display:inline-block;margin-left:6px;font-size:13px;color:var(--ui-text-secondary)}
.kd-cup-tag.mine{color:var(--kd-accent)}
.kd-cup-name{border:0;background:transparent;padding:0;font-size:14px;font-weight:600;color:var(--kd-accent);text-align:left;text-decoration:underline}
.kd-cup-live{min-width:12em;font-size:13px}
.kd-cup-facts{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:4px 16px;margin:6px 0}
.kd-cup-facts div{display:flex;justify-content:space-between;gap:8px;border-bottom:1px solid var(--ui-stroke-secondary);padding:3px 0}
.kd-cup-facts dt{font-size:13px;color:var(--ui-text-secondary)}
.kd-cup-facts dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
.kd-cup-summary{font-weight:550}
.kd-cup-short{display:inline-block;margin-left:8px;font-size:13px;color:var(--ui-text-secondary)}
.kd-cup-group ul{margin:4px 0 10px;padding:0;list-style:none}
.kd-cup-group li{margin:0;border-bottom:1px solid var(--ui-stroke-secondary)}
.kd-cup-row{display:block;width:100%;border:0;background:transparent;padding:5px 2px;font-size:14px;color:inherit;text-align:left;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kd-cup-row::before{content:"\\25B8";display:inline-block;width:1em;color:var(--ui-text-secondary)}
.kd-cup-row[aria-expanded=true]::before{content:"\\25BE"}
.kd-cup-row .kd-cup-pname{font-weight:600}
.kd-cup-says{margin:0 0 6px 1em;font-size:13px;color:var(--ui-text-secondary)}
.kd-cup-confirm{margin:8px 0;padding:10px 12px;border:1px solid var(--ui-stroke-secondary);border-radius:8px;background:var(--ui-bg-card)}
.kd-cup-events{max-height:260px;overflow:auto;margin:4px 0;padding-left:18px;font-size:13px}
@container (max-width:640px){
.kd-cup-table thead tr{display:flex;flex-wrap:wrap;gap:4px 10px}
.kd-cup-table thead th{border:0;padding:2px 0}
.kd-cup-table tbody tr{display:grid;grid-template-columns:1fr 1fr;gap:2px 10px;padding:6px 0;border-bottom:1px solid var(--ui-stroke-secondary)}
.kd-cup-table tbody td{border:0;padding:1px 0}
.kd-cup-table tbody td[data-label]::before{content:attr(data-label) ": ";font-size:13px;color:var(--ui-text-secondary)}
.kd-cup-table tbody td.wide{grid-column:1 / -1}
}
`

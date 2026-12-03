// Lists the top-level windows that are visible right now, as `pid|class` lines, through user32 EnumWindows.
// Tests diff two snapshots to prove a spawn did not open a console window. Windows only.

import { execFileSync } from 'node:child_process'

const SCRIPT = String.raw`
Add-Type @"
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public class W {
  public delegate bool P(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(P p, IntPtr l);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr h, out int pid);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  public static List<string> All() { var r = new List<string>(); EnumWindows((h,l)=>{ if(IsWindowVisible(h)){ int pid; GetWindowThreadProcessId(h,out pid); var s=new StringBuilder(256); GetClassName(h,s,256); r.Add(pid+"|"+s); } return true;}, IntPtr.Zero); return r; }
}
"@
[W]::All() | Sort-Object
`

export interface VisibleWindow {
  className: string
  pid: number
}

export function visibleWindows(): VisibleWindow[] {
  const out = execFileSync(
    'powershell.exe',
    ['-NoProfile', '-NonInteractive', '-EncodedCommand', Buffer.from(SCRIPT, 'utf16le').toString('base64')],
    { encoding: 'utf8', timeout: 60_000, windowsHide: true }
  )

  return out
    .split(/\r?\n/)
    .map(line => line.trim())
    .filter(Boolean)
    .map(line => {
      const [pid, ...rest] = line.split('|')

      return { className: rest.join('|'), pid: Number(pid) }
    })
}

/** Windows that exist in `after` but not in `before` (same pid and class). */
export function newWindows(before: VisibleWindow[], after: VisibleWindow[]): VisibleWindow[] {
  const seen = new Set(before.map(w => `${w.pid}|${w.className}`))

  return after.filter(w => !seen.has(`${w.pid}|${w.className}`))
}

/**
 * Human-speed demo recording helpers for the desktop app: a visible cursor
 * that glides to each target before it clicks, typing at reading speed, and a
 * scene log (title + seconds from the start of the recording) that narration
 * is timed against. The scene log shape matches Force 2.1's
 * Tools/demo-video/build_demo_video.py input.
 */

import * as fs from 'node:fs'
import * as path from 'node:path'

import type { Locator, Page } from '@playwright/test'

export const DEMO_DIR_VARIABLE = 'HERMES_DEMO_DIR'

export function demoOutputRoot(): string | null {
  const dir = process.env[DEMO_DIR_VARIABLE]

  return dir && dir.length > 0 ? dir : null
}

export const CURSOR_OVERLAY = `(() => {
  const install = () => {
    if (document.getElementById('demo-cursor')) return;
    const style = document.createElement('style');
    style.textContent = \`
      #demo-cursor { position: fixed; left: 0; top: 0; width: 22px; height: 22px; margin: -11px 0 0 -11px;
        border-radius: 50%; background: rgba(0, 188, 212, 0.35); border: 2px solid #00bcd4;
        box-shadow: 0 0 10px rgba(0, 188, 212, 0.8); pointer-events: none; z-index: 2147483647; }
      .demo-ripple { position: fixed; width: 22px; height: 22px; margin: -11px 0 0 -11px; border-radius: 50%;
        border: 3px solid #00bcd4; pointer-events: none; z-index: 2147483646;
        animation: demo-ripple 600ms ease-out forwards; }
      @keyframes demo-ripple { from { transform: scale(1); opacity: 1; } to { transform: scale(3.2); opacity: 0; } }\`;
    document.documentElement.appendChild(style);
    const dot = document.createElement('div');
    dot.id = 'demo-cursor';
    document.documentElement.appendChild(dot);
  };
  window.addEventListener('mousemove', (e) => {
    install();
    const dot = document.getElementById('demo-cursor');
    dot.style.left = e.clientX + 'px';
    dot.style.top = e.clientY + 'px';
  }, true);
  window.addEventListener('mousedown', (e) => {
    const r = document.createElement('div');
    r.className = 'demo-ripple';
    r.style.left = e.clientX + 'px';
    r.style.top = e.clientY + 'px';
    document.documentElement.appendChild(r);
    setTimeout(() => r.remove(), 700);
  }, true);
  install();
})();`

export interface DemoScene {
  title: string
  at: number
}

export class DemoRecorder {
  readonly scenes: DemoScene[] = []
  private readonly started = Date.now()
  private x: number
  private y: number

  constructor(
    readonly page: Page,
    readonly name: string,
    readonly outDir: string,
    readonly width: number,
    readonly height: number
  ) {
    this.x = width / 2
    this.y = height / 2
  }

  /** Puts the cursor overlay into the already-loaded window and every later navigation. */
  async installCursor(): Promise<void> {
    await this.page.addInitScript(CURSOR_OVERLAY)
    await this.page.evaluate(CURSOR_OVERLAY)
    await this.page.mouse.move(this.x, this.y)
  }

  scene(title: string): void {
    this.scenes.push({ title, at: Math.round((Date.now() - this.started) / 10) / 100 })
  }

  async pause(ms: number): Promise<void> {
    await this.page.waitForTimeout(ms)
  }

  async glideTo(target: Locator): Promise<void> {
    await target.scrollIntoViewIfNeeded()
    const box = await target.boundingBox()

    if (!box) {
      throw new Error(`demo target has no box on screen: ${target}`)
    }

    const toX = box.x + box.width / 2
    const toY = box.y + box.height / 2
    const distance = Math.hypot(toX - this.x, toY - this.y)
    const steps = Math.min(45, Math.max(12, Math.round(distance / 25)))

    for (let i = 1; i <= steps; i++) {
      const t = i / steps
      const eased = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2
      await this.page.mouse.move(this.x + (toX - this.x) * eased, this.y + (toY - this.y) * eased)
      await this.pause(14)
    }

    this.x = toX
    this.y = toY
  }

  async glideClick(target: Locator): Promise<void> {
    await this.glideTo(target)
    await this.pause(250)
    await this.page.mouse.click(this.x, this.y)
    await this.pause(400)
  }

  /** Types at reading speed into whatever has focus. */
  async type(text: string): Promise<void> {
    await this.page.keyboard.type(text, { delay: 70 })
    await this.pause(300)
  }

  get videoPath(): string {
    return path.join(this.outDir, `${this.name}.webm`)
  }

  get sceneLogPath(): string {
    return path.join(this.outDir, `${this.name}.scenes.json`)
  }

  writeSceneLog(): void {
    const log = { recording: this.name, width: this.width, height: this.height, scenes: this.scenes }
    fs.writeFileSync(this.sceneLogPath, JSON.stringify(log, null, 2), 'utf8')
  }
}

/** Register happy-dom globals manually (GlobalRegistrator is unreliable under bun 1.3.x).
 *  Loaded via [test] preload in bunfig.toml — must run BEFORE any @testing-library import,
 *  because RTL's `screen` binds document.body once at module-load time. */
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
const g = globalThis as any

for (const key of [
  'window',
  'document',
  'navigator',
  'localStorage',
  'sessionStorage',
  'customElements',
  'Event',
  'CustomEvent',
  'EventTarget',
  'MutationObserver',
  'ResizeObserver',
  'HTMLElement',
  'HTMLInputElement',
  'HTMLTextAreaElement',
  'Element',
  'Node',
  'getComputedStyle',
  'requestAnimationFrame',
  'cancelAnimationFrame',
  'btoa',
  'atob',
]) {
  const val = (win as any)[key]
  if (val === undefined) continue
  try {
    Object.defineProperty(g, key, { value: val, writable: true, enumerable: true, configurable: true })
  } catch {
    /* bun-native readonly global (e.g. navigator) — leave as-is */
  }
}
g.window = win

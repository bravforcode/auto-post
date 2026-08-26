/** Dark-mode toggle — persists 'ap_theme' in localStorage, toggles `.dark` on <html>. */
import { useState } from 'react'

const KEY = 'ap_theme'

export type Theme = 'light' | 'dark'

export function getTheme(): Theme {
  return localStorage.getItem(KEY) === 'dark' ? 'dark' : 'light'
}

export function applyTheme(t: Theme) {
  document.documentElement.classList.toggle('dark', t === 'dark')
}

/** Call once at startup before React mounts. */
export function initTheme() {
  applyTheme(getTheme())
}

export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(getTheme)
  const flip = () => {
    const next: Theme = theme === 'dark' ? 'light' : 'dark'
    localStorage.setItem(KEY, next)
    applyTheme(next)
    setTheme(next)
  }
  return (
    <button
      onClick={flip}
      data-testid="theme-toggle"
      aria-label="toggle dark mode"
      title="Toggle dark mode"
      className="rounded-lg border px-2 py-1.5 text-sm leading-none hover:bg-gray-100 dark:border-gray-600 dark:hover:bg-gray-700"
    >
      {theme === 'dark' ? '☀️' : '🌙'}
    </button>
  )
}

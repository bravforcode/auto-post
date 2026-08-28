/** Top-level crash guard — shows message + reload instead of a blank page. */
import React from 'react'

interface State {
  error: Error | null
}

export default class ErrorBoundary extends React.Component<{ children: React.ReactNode }, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  /** Copy the error message to the clipboard. Falls back to a no-op
   * (no throw) if the Clipboard API is unavailable (e.g. insecure
   * context) so the button still works visually. */
  copyError = async (): Promise<void> => {
    const text = this.state.error?.stack ?? this.state.error?.message ?? 'unknown error'
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text)
      } else {
        // Fallback: legacy execCommand path. Some browsers + InsecureContext
        // don't expose Clipboard API; this still works there.
        const ta = document.createElement('textarea')
        ta.value = text
        ta.style.position = 'fixed'
        ta.style.opacity = '0'
        document.body.appendChild(ta)
        ta.select()
        document.execCommand('copy')
        document.body.removeChild(ta)
      }
    } catch {
      // best-effort — never escalate the error from a crash handler
    }
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div
        role="alert"
        className="mx-auto mt-16 max-w-xl rounded-xl border border-red-200 bg-red-50 p-6 text-center dark:border-red-900 dark:bg-red-950"
      >
        <h2 className="font-semibold text-red-700 dark:text-red-300">Something went wrong</h2>
        <p className="mt-2 break-all text-sm text-red-600 dark:text-red-400">{this.state.error.message}</p>
        <div className="mt-4 flex justify-center gap-2">
          <button
            onClick={() => this.copyError()}
            data-testid="copy-error"
            className="rounded-lg border border-red-300 bg-white px-3 py-1.5 text-xs font-medium text-red-700 hover:bg-red-100 dark:border-red-800 dark:bg-red-900 dark:text-red-200 dark:hover:bg-red-800"
          >
            Copy error
          </button>
          <button
            onClick={() => window.location.reload()}
            data-testid="reload"
            className="rounded-lg bg-red-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-700"
          >
            Reload
          </button>
        </div>
      </div>
    )
  }
}

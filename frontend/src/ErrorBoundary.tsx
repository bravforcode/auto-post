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

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div
        role="alert"
        className="mx-auto mt-16 max-w-xl rounded-xl border border-red-200 bg-red-50 p-6 text-center dark:border-red-900 dark:bg-red-950"
      >
        <h2 className="font-semibold text-red-700 dark:text-red-300">Something went wrong</h2>
        <p className="mt-2 break-all text-sm text-red-600 dark:text-red-400">{this.state.error.message}</p>
        <button
          onClick={() => window.location.reload()}
          className="mt-4 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-700"
        >
          Reload
        </button>
      </div>
    )
  }
}

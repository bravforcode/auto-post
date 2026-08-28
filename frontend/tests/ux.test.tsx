/** UX hardening suite — toasts, keyboard shortcuts, ErrorBoundary, theme toggle. */
import './happydom'
// must be set before React act() runs (RTL reads it dynamically)
;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true
import { beforeEach, describe, expect, test } from 'bun:test'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import React from 'react'
import ContentEngine from '../src/ContentEngine'
import ErrorBoundary from '../src/ErrorBoundary'
import { AuthProvider } from '../src/auth'
import { ToastProvider } from '../src/toast'
import { ThemeToggle } from '../src/theme'

function fakeJwt(payload: object): string {
  const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, '')
  return `${b64({ alg: 'HS256' })}.${b64(payload)}.sig`
}

const EMPTY = { total: 0, items: [] }

const DRAFT_A1 = {
  total: 1,
  items: [
    {
      id: 'a1', title: 'T', slug: 't', site: 'site_a', language: 'en',
      content_type: 'article', status: 'draft', target_keyword: null,
      meta_description: null, word_count: 10, body: 'b',
      created_at: '2026-08-25T00:00:00Z', published_at: null,
    },
  ],
}

function stubFetch() {
  ;(globalThis as any).fetch = (async (url: string) => {
    const body = url.includes('/articles?status=draft')
      ? DRAFT_A1
      : url.includes('/stats')
        ? { published_articles: 0, pending_review: 1, traffic_30d: 0, clicks_30d: 0, revenue_30d: 0 }
        : EMPTY
    return { ok: true, status: 200, json: async () => body } as Response
  }) as typeof fetch
}

function makeWrapper() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={qc}>
      <AuthProvider>
        <ToastProvider>{children}</ToastProvider>
      </AuthProvider>
    </QueryClientProvider>
  )
}

async function renderArticles() {
  localStorage.setItem('ap_token', fakeJwt({ sub: 't@t', role: 'approver' }))
  const Wrapper = makeWrapper()
  await act(async () => {
    render(
      <Wrapper>
        <ContentEngine />
      </Wrapper>,
    )
  })
  // Flush useEffect + query resolution microtasks.
  await act(async () => {
    await new Promise((r) => setTimeout(r, 0))
  })
}

function keyOn(el: Element, key: string) {
  const Kbd = (globalThis as any).window.KeyboardEvent
  el.dispatchEvent(new Kbd('keydown', { key, bubbles: true, cancelable: true }))
}

describe('UX hardening', () => {
  beforeEach(() => {
    cleanup()
    localStorage.clear()
    document.documentElement.classList.remove('dark')
    stubFetch()
  })

  test('approve click shows success toast', async () => {
    await renderArticles()
    await act(async () => {
      (screen.getByTestId('approve-a1') as HTMLElement).click()
    })
    await waitFor(
      () => expect(screen.getByTestId('toast-success').textContent).toBe('Article approved'),
      { timeout: 3000 },
    )
  })

  test("keyDown 'a' on draft row approves and toasts", async () => {
    await renderArticles()
    keyOn(screen.getByTestId('draft-row-a1'), 'a')
    await waitFor(() => expect(screen.getByTestId('toast-success')).toBeTruthy(), { timeout: 3000 })
  })

  test("keyDown 'r' targeting INPUT is ignored (no toast)", async () => {
    await renderArticles()
    await act(async () => {
      (screen.getByTestId('reject-a1') as HTMLElement).click()
    })
    await act(async () => {
      await new Promise((r) => setTimeout(r, 0))
    })
    keyOn(screen.getByTestId('reject-reason-a1'), 'r')
    await new Promise((r) => setTimeout(r, 300))
    expect(screen.queryByTestId('toast-success')).toBeNull()
    expect(screen.queryByTestId('toast-error')).toBeNull()
  })

  test('ErrorBoundary catches crash and offers Reload', () => {
    function Boom(): any {
      throw new Error('Boom')
    }
    render(
      <ErrorBoundary>
        <Boom />
      </ErrorBoundary>,
    )
    expect(screen.getByRole('alert')).toBeTruthy()
    expect(screen.getByText('Reload')).toBeTruthy()
  })

  test('ThemeToggle flips dark class and persists ap_theme', () => {
    render(<ThemeToggle />)
    const btn = screen.getByTestId('theme-toggle') as HTMLElement
    act(() => {
      btn.click()
    })
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(localStorage.getItem('ap_theme')).toBe('dark')
    act(() => {
      btn.click()
    })
    expect(document.documentElement.classList.contains('dark')).toBe(false)
    expect(localStorage.getItem('ap_theme')).toBe('light')
  })
})

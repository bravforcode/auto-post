/** RBAC UI gating + tab switching — renders real components with stubbed fetch. */
import './happydom'
import { beforeEach, describe, expect, test } from 'bun:test'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import React from 'react'
import ContentEngine from '../src/ContentEngine'
import { AuthProvider } from '../src/auth'
import { roleFromToken } from '../src/roles'

// `flushEffects` waits for React's microtask queue + a tick of
// requestAnimationFrame so that updates from query resolution,
// async state setters, and useEffect callbacks all settle inside
// a single `act()` boundary. Without this, React 18's concurrent
// renderer warns that "an update to X was not wrapped in act()".
async function flushEffects() {
  await act(async () => {
    await new Promise((r) => setTimeout(r, 0))
  })
}

function fakeJwt(payload: object): string {
  const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, '')
  return `${b64({ alg: 'HS256' })}.${b64(payload)}.sig`
}

const EMPTY = { total: 0, items: [] }

function stubFetch() {
  // minimal fixtures for every query the shell+tabs fire
  ;(globalThis as any).fetch = (async (url: string) => {
    const body =
      url.includes('/stats')
        ? { published_articles: 0, pending_review: 0, traffic_30d: 0, clicks_30d: 0, revenue_30d: 0 }
        : url.includes('/auth/token')
          ? { access_token: fakeJwt({ sub: 'x@x', role: 'approver' }), role: 'approver' }
          : EMPTY
    return {
      ok: true,
      status: 200,
      json: async () => body,
    } as Response
  }) as typeof fetch
}

function makeWrapper() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={qc}>
      <AuthProvider>{children}</AuthProvider>
    </QueryClientProvider>
  )
}

async function renderAs(role: 'viewer' | 'editor' | 'approver') {
  localStorage.setItem('ap_token', fakeJwt({ sub: 't@t', role }))
  const Wrapper = makeWrapper()
  let result: any
  await act(async () => {
    result = render(
      <Wrapper>
        <ContentEngine />
      </Wrapper>,
    )
  })
  await flushEffects()
  return result
}

describe('ContentEngine RBAC UI', () => {
  beforeEach(() => {
    cleanup()
    localStorage.clear()
    stubFetch()
  })

  test('renders all three tabs', async () => {
    await renderAs('approver')
    for (const t of ['tab-articles', 'tab-social', 'tab-reels']) {
      expect(screen.getByTestId(t)).toBeTruthy()
    }
    expect(screen.getByTestId('articles-tab')).toBeTruthy()
  })

  test('switching to social tab shows social panel', async () => {
    await renderAs('approver')
    await act(async () => {
      (screen.getByTestId('tab-social') as HTMLElement).click()
    })
    await flushEffects()
    expect(screen.getByTestId('social-tab')).toBeTruthy()
    expect(screen.queryByTestId('articles-tab')).toBeNull()
  })

  test('approver sees Approve buttons in draft queue', async () => {
    // one draft article fixture
    ;(globalThis as any).fetch = (async (url: string) => {
      const body = url.includes('/articles?status=draft')
        ? {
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
        : url.includes('/stats')
          ? { published_articles: 0, pending_review: 1, traffic_30d: 0, clicks_30d: 0, revenue_30d: 0 }
          : EMPTY
      return { ok: true, status: 200, json: async () => body } as Response
    }) as typeof fetch
    await renderAs('approver')
    expect(screen.getByTestId('approve-a1')).toBeTruthy()
    expect(screen.getByTestId('reject-a1')).toBeTruthy()
  })

  test('viewer sees NO approve/reject buttons (spec §2.1)', async () => {
    ;(globalThis as any).fetch = (async (url: string) => {
      const body = url.includes('/articles?status=draft')
        ? {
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
        : url.includes('/stats')
          ? { published_articles: 0, pending_review: 1, traffic_30d: 0, clicks_30d: 0, revenue_30d: 0 }
          : EMPTY
      return { ok: true, status: 200, json: async () => body } as Response
    }) as typeof fetch
    await renderAs('viewer')
    expect(screen.queryByTestId('approve-a1')).toBeNull()
    expect(screen.queryByTestId('reject-a1')).toBeNull()
    // viewer still sees the queue itself
    expect(screen.getByTestId('draft-queue')).toBeTruthy()
  })

  test('signed-out state shows auth bar; token sets role badge', async () => {
    const Wrapper = makeWrapper()
    let first: any
    await act(async () => {
      first = render(
        <Wrapper>
          <ContentEngine />
        </Wrapper>,
      )
    })
    expect(screen.getByTestId('auth-dev-signin')).toBeTruthy()
    await act(async () => {
      first.unmount()
    })
    cleanup()

    localStorage.setItem('ap_token', fakeJwt({ sub: 'x@x', role: 'editor' }))
    await act(async () => {
      render(
        <Wrapper>
          <ContentEngine />
        </Wrapper>,
      )
    })
    await flushEffects()
    expect(screen.getByTestId('role-badge').textContent).toBe('editor')
    expect(roleFromToken(localStorage.getItem('ap_token')!)).toBe('editor')
  })
})

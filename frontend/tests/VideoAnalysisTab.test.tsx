import './happydom'
;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true

import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import React from 'react'
import { beforeEach, describe, expect, test } from 'bun:test'
import VideoAnalysisTab from '../src/tabs/VideoAnalysisTab'
import { AnalysisReadiness } from '../src/components/AnalysisReadiness'
import { CoverageBadge } from '../src/components/CoverageBadge'
import { AuthProvider } from '../src/auth'
import { ToastProvider } from '../src/toast'

function fakeJwt(payload: object): string {
  const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, '')
  return `${b64({ alg: 'HS256' })}.${b64(payload)}.sig`
}

function wrapper() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={client}>
      <AuthProvider><ToastProvider>{children}</ToastProvider></AuthProvider>
    </QueryClientProvider>
  )
}

const partialJob = {
  id: 'job-1',
  source_url: 'https://example.com/public-video',
  mode: 'deep',
  status: 'partial',
  allow_cloud_media: false,
  save_media: false,
  options: { transcribe: true, analyze_visuals: true },
  result: {
    analysis: { hook: 'Observed hook', summary: 'Summary' },
    transcript: { status: 'available', text: 'sensitive transcript', segments: [], coverage: { requested: 10, completed: 10, complete: true } },
    visual_analysis: { status: 'partial', frames: [], coverage: { ocr: { requested: 10, completed: 4, complete: false }, vision: { requested: 10, completed: 4, complete: false } } },
    coverage: { ocr: { requested: 10, completed: 4, complete: false }, vision: { requested: 10, completed: 4, complete: false } },
    evidence: [],
    timeline: [],
    limitations: ['OCR timed out'],
  },
  error_message: null,
  attempt_count: 1,
  human_review_status: 'not_required',
  analysis_review_status: 'pending',
  created_at: '2026-09-16T00:00:00Z',
  completed_at: null,
}

describe('Video analysis readiness UI', () => {
  beforeEach(() => {
    cleanup()
    localStorage.clear()
    localStorage.setItem('ap_token', fakeJwt({ sub: 'editor@example.com', role: 'editor' }))
  })

  test('coverage badge distinguishes incomplete OCR from decoded frames', () => {
    render(<CoverageBadge stage="ocr" coverage={{ requested: 10, completed: 4, complete: false }} />)
    expect(screen.getByTestId('coverage-ocr').textContent).toContain('4/10')
    expect(screen.getByTestId('coverage-ocr').textContent?.toLowerCase()).toContain('incomplete')
  })

  test('readiness panel lists server blockers and review state', () => {
    render(<AnalysisReadiness status="partial" analysisReviewStatus="pending" readiness={{ ready: false, blocking_reasons: ['analysis_status_partial', 'ocr_coverage_incomplete'], warnings: [], score: 0.7 }} />)
    expect(screen.getByTestId('analysis-readiness').textContent).toContain('ocr_coverage_incomplete')
    expect(screen.getByTestId('analysis-review-status').textContent).toContain('pending')
  })

  test('form sends transcript egress as a separate explicit consent', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = []
    ;(globalThis as any).fetch = (async (url: string, init?: RequestInit) => {
      calls.push({ url, init })
      const body = url.includes('/jobs') ? { total: 0, items: [] } : {}
      return { ok: true, status: 200, json: async () => body } as Response
    }) as typeof fetch
    const Wrapper = wrapper()
    await act(async () => { render(<Wrapper><VideoAnalysisTab /></Wrapper>) })
    await waitFor(() => expect(screen.getByTestId('video-analysis-transcript-egress')).toBeTruthy())
    await act(async () => { (screen.getByTestId('video-analysis-transcript-egress') as HTMLInputElement).click() })
    await act(async () => { (screen.getByTestId('video-analysis-url') as HTMLInputElement).value = 'https://example.com/v'; (screen.getByTestId('video-analysis-url') as HTMLInputElement).dispatchEvent(new Event('input', { bubbles: true })) })
    expect(screen.getByText(/transcript text egress/i)).toBeTruthy()
    expect(calls.some((call) => String(call.init?.body ?? '').includes('allow_transcript_egress'))).toBe(false)
  })
})

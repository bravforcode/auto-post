import React from 'react'

export interface AnalysisReadinessResult {
  ready: boolean
  blocking_reasons?: string[]
  warnings?: string[]
  score?: number
}

interface Props {
  status: string
  analysisReviewStatus?: string
  readiness?: AnalysisReadinessResult | null
  canReview?: boolean
  reviewPending?: boolean
  onReview?: (decision: 'approved' | 'rejected') => void
}

export function AnalysisReadiness({ status, analysisReviewStatus = 'not_required', readiness, canReview = false, reviewPending = false, onReview }: Props) {
  const blockers = readiness?.blocking_reasons ?? []
  const ready = readiness?.ready === true
  return (
    <section data-testid="analysis-readiness" className={`rounded-lg border p-3 text-xs ${ready ? 'border-green-200 bg-green-50 text-green-900' : 'border-amber-200 bg-amber-50 text-amber-950'}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="font-semibold">Publish readiness: {ready ? 'ready' : 'blocked'}</div>
        {typeof readiness?.score === 'number' && <span>score {Math.round(readiness.score * 100)}%</span>}
      </div>
      <div className="mt-1 flex flex-wrap gap-3" data-testid="analysis-review-status">
        <span>analysis status: {status}</span>
        <span>evidence review: {analysisReviewStatus}</span>
      </div>
      {blockers.length > 0 && <ul className="mt-2 list-disc space-y-0.5 pl-4" data-testid="analysis-readiness-blockers">{blockers.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
      {(readiness?.warnings ?? []).length > 0 && <p className="mt-2">Warnings: {(readiness?.warnings ?? []).join(' · ')}</p>}
      {canReview && onReview && ['completed', 'partial'].includes(status) && (
        <div className="mt-3 flex gap-2">
          <button type="button" disabled={reviewPending} onClick={() => onReview('approved')} className="rounded border border-green-300 px-2 py-1 font-medium text-green-800 disabled:opacity-50">Approve evidence</button>
          <button type="button" disabled={reviewPending} onClick={() => onReview('rejected')} className="rounded border border-red-300 px-2 py-1 font-medium text-red-800 disabled:opacity-50">Reject evidence</button>
        </div>
      )}
    </section>
  )
}

export default AnalysisReadiness

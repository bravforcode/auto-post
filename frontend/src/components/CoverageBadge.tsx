import React from 'react'

export type Coverage = Record<string, unknown>

function count(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

export function CoverageBadge({ stage, coverage }: { stage: string; coverage?: Coverage | null }) {
  const requested = count(coverage?.requested ?? coverage?.requested_count)
  const completed = count(coverage?.completed ?? coverage?.completed_count ?? coverage?.decoded ?? coverage?.processed)
  const skipped = count(coverage?.skipped ?? coverage?.skipped_count)
  const ratio = typeof coverage?.ratio === 'number' ? Math.max(0, Math.min(1, coverage.ratio)) : requested && requested > 0 && completed !== null ? completed / requested : null
  const complete = coverage?.complete === true
  const state = complete ? 'complete' : coverage ? 'incomplete' : 'missing'
  const counts = requested !== null && completed !== null ? `${completed}/${requested}` : completed !== null ? `${completed} completed` : 'coverage unavailable'
  const suffix = skipped !== null ? ` · ${skipped} skipped` : ''
  const percent = ratio === null ? '' : ` · ${Math.round(ratio * 100)}%`
  return (
    <span data-testid={`coverage-${stage}`} className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] ${complete ? 'bg-green-100 text-green-800' : 'bg-amber-100 text-amber-800'}`}>
      {stage} · {counts}{percent}{suffix} · {state}
    </span>
  )
}

export default CoverageBadge

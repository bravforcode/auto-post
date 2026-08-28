/** Articles tab — ported from original frontend/ContentEngine.tsx (stats,
 * draft queue, preview modal) + NEW: approved list with Publish/Schedule
 * actions (spec §2.3) gated by RBAC. */
import { useState, type KeyboardEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  AlertTriangle,
  CheckCircle,
  Clock,
  DollarSign,
  Eye,
  FileText,
  MousePointerClick,
  XCircle,
} from 'lucide-react'
import { apiFetch } from '../api'
import { useAuth } from '../auth'
import { can } from '../roles'
import { useToast } from '../toast'

interface Article {
  id: string
  title: string
  slug: string
  site: 'site_a' | 'site_b'
  language: 'en' | 'th'
  content_type: string
  status: string
  target_keyword: string | null
  meta_description: string | null
  word_count: number | null
  body: string
  created_at: string
  published_at: string | null
  scheduled_at?: string | null
}

interface ArticleList {
  total: number
  items: Article[]
}

interface Stats {
  published_articles: number
  pending_review: number
  traffic_30d: number
  clicks_30d: number
  revenue_30d: number
}

function ArticlePreviewModal({
  article,
  onClose,
  onApprove,
  onReject,
}: {
  article: Article
  onClose: () => void
  onApprove: () => void
  onReject: () => void
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/60 p-4 pt-16 backdrop-blur-sm">
      <div className="relative w-full max-w-3xl rounded-2xl border border-gray-200 bg-white shadow-2xl dark:border-gray-700 dark:bg-gray-900">
        <div className="flex items-start justify-between border-b p-4 dark:border-gray-700">
          <div>
            <h3 className="font-semibold text-gray-900 dark:text-white">{article.title}</h3>
            <p className="text-xs text-gray-600 dark:text-gray-600">
              {article.site} · {article.content_type} · {article.word_count ?? '—'} words
            </p>
          </div>
          <button onClick={onClose} aria-label="close" className="text-gray-600 hover:text-gray-600">
            <XCircle size={18} />
          </button>
        </div>
        <div className="max-h-[60vh] overflow-y-auto whitespace-pre-wrap p-4 text-sm text-gray-700 dark:text-gray-700">
          {article.body}
        </div>
        <div className="flex justify-end gap-2 border-t p-4 dark:border-gray-700">
          <button
            onClick={onReject}
            className="rounded-lg bg-red-50 px-3 py-1.5 text-xs font-medium text-red-600 hover:bg-red-100"
          >
            Reject
          </button>
          <button
            onClick={onApprove}
            className="rounded-lg bg-green-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-green-700"
          >
            Approve
          </button>
        </div>
      </div>
    </div>
  )
}

export default function ArticlesTab() {
  const { role } = useAuth()
  const qc = useQueryClient()
  const [previewArticle, setPreviewArticle] = useState<Article | null>(null)
  const [showRejectInput, setShowRejectInput] = useState<string | null>(null)
  const [rejectReason, setRejectReason] = useState('')
  const [scheduleFor, setScheduleFor] = useState<string | null>(null)
  const [scheduleAt, setScheduleAt] = useState('')
  const [error, setError] = useState<string | null>(null)
  const toast = useToast()

  const { data: stats, isLoading: statsLoading } = useQuery<Stats>({
    queryKey: ['content_stats'],
    queryFn: () => apiFetch<Stats>(`/api/v1/content/stats`),
    refetchInterval: 60_000,
  })
  const { data: drafts, isLoading: draftsLoading } = useQuery<ArticleList>({
    queryKey: ['content_drafts'],
    queryFn: () => apiFetch<ArticleList>(`/api/v1/content/articles?status=draft&limit=50`),
    refetchInterval: 30_000,
  })
  const { data: approved } = useQuery<ArticleList>({
    queryKey: ['content_approved'],
    queryFn: () => apiFetch<ArticleList>(`/api/v1/content/articles?status=approved&limit=50`),
    refetchInterval: 30_000,
  })
  const { data: published } = useQuery<ArticleList>({
    queryKey: ['content_published'],
    queryFn: () => apiFetch<ArticleList>(`/api/v1/content/articles?status=published&limit=20`),
  })

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['content_drafts'] })
    qc.invalidateQueries({ queryKey: ['content_approved'] })
    qc.invalidateQueries({ queryKey: ['content_stats'] })
    qc.invalidateQueries({ queryKey: ['content_published'] })
  }

  const approveMutation = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/api/v1/content/articles/${id}/approve`, {
        method: 'PATCH',
        body: JSON.stringify({}),
      }),
    onSuccess: () => {
      invalidate()
      setPreviewArticle(null)
      toast('success', 'Article approved')
    },
    onError: (e: Error) => {
      setError(e.message)
      toast('error', e.message)
    },
  })
  const rejectMutation = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) =>
      apiFetch(`/api/v1/content/articles/${id}/reject`, {
        method: 'PATCH',
        body: JSON.stringify({ review_notes: reason }),
      }),
    onSuccess: () => {
      invalidate()
      setShowRejectInput(null)
      setRejectReason('')
      setPreviewArticle(null)
      toast('success', 'Article rejected')
    },
    onError: (e: Error) => {
      setError(e.message)
      toast('error', e.message)
    },
  })
  const publishMutation = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/api/v1/content/articles/${id}/publish`, { method: 'POST' }),
    onSuccess: () => {
      invalidate()
      toast('success', 'Article published')
    },
    onError: (e: Error) => {
      setError(e.message)
      toast('error', e.message)
    },
  })
  const scheduleMutation = useMutation({
    mutationFn: ({ id, at }: { id: string; at: string }) =>
      apiFetch(`/api/v1/content/schedule`, {
        method: 'POST',
        body: JSON.stringify({ article_id: id, scheduled_at: new Date(at).toISOString() }),
      }),
    onSuccess: () => {
      invalidate()
      setScheduleFor(null)
      setScheduleAt('')
      toast('success', 'Publish scheduled')
    },
    onError: (e: Error) => {
      setError(e.message)
      toast('error', e.message)
    },
  })

  const isTypingTarget = (t: EventTarget | null) =>
    t instanceof HTMLElement && ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName)
  const onDraftKey = (e: KeyboardEvent<HTMLTableRowElement>, id: string) => {
    if (isTypingTarget(e.target)) return
    if (e.key === 'a' && can(role, 'approve')) approveMutation.mutate(id)
    else if (e.key === 'r' && can(role, 'reject')) setShowRejectInput(id)
  }
  const onApprovedKey = (e: KeyboardEvent<HTMLDivElement>, id: string) => {
    if (isTypingTarget(e.target)) return
    if (e.key === 'p' && can(role, 'publish')) publishMutation.mutate(id)
    else if (e.key === 's' && can(role, 'schedule')) {
      setScheduleFor(id)
      setTimeout(() => document.getElementById(`schedule-input-${id}`)?.focus(), 0)
    }
  }

  const statCards = [
    { label: 'Articles Published', value: stats?.published_articles ?? 0, icon: FileText, color: 'blue' },
    { label: 'Traffic (30d)', value: stats?.traffic_30d ?? 0, icon: Activity, color: 'green' },
    { label: 'Affiliate Clicks (30d)', value: stats?.clicks_30d ?? 0, icon: MousePointerClick, color: 'purple' },
    { label: 'Revenue (30d)', value: `$${(stats?.revenue_30d ?? 0).toFixed(2)}`, icon: DollarSign, color: 'yellow' },
  ]
  const colorMap: Record<string, string> = {
    blue: 'bg-blue-50 text-blue-600 dark:bg-blue-900/20 dark:text-blue-400',
    green: 'bg-green-50 text-green-600 dark:bg-green-900/20 dark:text-green-400',
    purple: 'bg-purple-50 text-purple-600 dark:bg-purple-900/20 dark:text-purple-400',
    yellow: 'bg-yellow-50 text-yellow-600 dark:bg-yellow-900/20 dark:text-yellow-400',
  }

  return (
    <div className="space-y-6" data-testid="articles-tab">
      {error && (
        <div className="rounded-lg bg-red-50 px-4 py-2 text-sm text-red-600" role="alert">
          {error}
        </div>
      )}
      {previewArticle && (
        <ArticlePreviewModal
          article={previewArticle}
          onClose={() => setPreviewArticle(null)}
          onApprove={() => approveMutation.mutate(previewArticle.id)}
          onReject={() => rejectMutation.mutate({ id: previewArticle.id, reason: rejectReason || 'Rejected from preview' })}
        />
      )}

      <div className="ap-stats grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {statCards.map((card) => {
          const Icon = card.icon
          return (
            <div key={card.label} className="rounded-xl border bg-white p-5 shadow-sm dark:border-gray-700 dark:bg-gray-800">
              <div className="flex items-center gap-3">
                <div className={`rounded-lg p-2.5 ${colorMap[card.color]}`}>
                  <Icon size={20} />
                </div>
                <div>
                  <p className="text-xs font-medium text-gray-600 dark:text-gray-600">{card.label}</p>
                  <p className="mt-0.5 text-2xl font-bold text-gray-900 dark:text-white">
                    {statsLoading ? '—' : card.value}
                  </p>
                </div>
              </div>
            </div>
          )
        })}
      </div>

      {/* Pending Approval Queue */}
      <section className="rounded-xl border bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800" data-testid="draft-queue">
        <div className="flex items-center justify-between border-b p-4 dark:border-gray-700">
          <h2 className="font-semibold text-gray-900 dark:text-white">
            Pending Review <span className="ml-2 text-gray-600">({drafts?.total ?? 0})</span>
          </h2>
          {(stats?.pending_review ?? 0) > 0 && (
            <span className="flex items-center gap-2 rounded-full bg-amber-50 px-3 py-1.5 text-sm font-medium text-amber-700 dark:bg-amber-900/20 dark:text-amber-400">
              <AlertTriangle size={14} /> {stats!.pending_review} pending review
            </span>
          )}
        </div>
        {draftsLoading ? (
          <div className="p-8 text-center text-sm text-gray-600">Loading drafts…</div>
        ) : !drafts?.items?.length ? (
          <div className="p-8 text-center text-sm text-gray-600">No drafts pending review. Pipeline is clear ✓</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="ap-table w-full text-sm">
              <thead className="bg-gray-50 dark:bg-gray-700/50">
                <tr>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 dark:text-gray-700">Title</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 dark:text-gray-700">Site</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 dark:text-gray-700">Words</th>
                  <th className="px-4 py-3 text-right font-medium text-gray-600 dark:text-gray-700">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y dark:divide-gray-700">
                {drafts.items.map((a) => (
                  <tr key={a.id} tabIndex={0} data-testid={`draft-row-${a.id}`} onKeyDown={(e) => onDraftKey(e, a.id)} className="outline-none hover:bg-gray-50 focus-visible:bg-gray-100 dark:hover:bg-gray-700/30 dark:focus-visible:bg-gray-700/40">
                    <td data-label="Title" className="max-w-xs px-4 py-3 font-medium text-gray-900 dark:text-white">
                      <p className="truncate">{a.title}</p>
                      <p className="text-[10px] uppercase tracking-wide text-gray-600 opacity-70">[a]pprove · [r]eject</p>
                    </td>
                    <td data-label="Site" className="px-4 py-3">
                      <span className="rounded-full bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-700 dark:bg-blue-900/30 dark:text-blue-300">{a.site}</span>
                    </td>
                    <td data-label="Words" className="px-4 py-3 text-gray-600 dark:text-gray-600">{a.word_count?.toLocaleString() ?? '—'}</td>
                    <td data-label="Actions" className="px-4 py-3 text-right">
                      {showRejectInput === a.id ? (
                        <div className="flex items-center justify-end gap-2">
                          <input
                            autoFocus
                            value={rejectReason}
                            onChange={(e) => setRejectReason(e.target.value)}
                            placeholder="Reason (required)"
                            data-testid={`reject-reason-${a.id}`}
                            className="rounded-lg border px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-700 dark:text-white"
                          />
                          <button
                            onClick={() => rejectMutation.mutate({ id: a.id, reason: rejectReason })}
                            disabled={rejectMutation.isPending || !rejectReason}
                            className="rounded-lg bg-red-600 px-2 py-1 text-xs text-white hover:bg-red-700 disabled:opacity-50"
                          >
                            Confirm
                          </button>
                          <button onClick={() => setShowRejectInput(null)} className="rounded-lg border px-2 py-1 text-xs text-gray-600 hover:bg-gray-100 dark:border-gray-600 dark:hover:bg-gray-700">
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <div className="flex items-center justify-end gap-1.5">
                          <button onClick={() => setPreviewArticle(a)} className="flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs text-gray-600 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-700 dark:hover:bg-gray-700">
                            <Eye size={12} /> Preview
                          </button>
                          {can(role, 'approve') && (
                            <button
                              id={`approve-${a.id}`}
                              data-testid={`approve-${a.id}`}
                              onClick={() => approveMutation.mutate(a.id)}
                              disabled={approveMutation.isPending}
                              className="flex items-center gap-1 rounded-lg bg-green-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-green-700 disabled:opacity-50"
                            >
                              <CheckCircle size={12} /> Approve
                            </button>
                          )}
                          {can(role, 'reject') && (
                            <button
                              id={`reject-${a.id}`}
                              data-testid={`reject-${a.id}`}
                              onClick={() => setShowRejectInput(a.id)}
                              className="flex items-center gap-1 rounded-lg bg-red-50 px-2.5 py-1 text-xs font-medium text-red-600 hover:bg-red-100 dark:bg-red-900/20 dark:text-red-400 dark:hover:bg-red-900/30"
                            >
                              <XCircle size={12} /> Reject
                            </button>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Approved — Publish / Schedule */}
      {!!approved?.items?.length && (
        <section className="rounded-xl border bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800" data-testid="approved-queue">
          <div className="border-b p-4 dark:border-gray-700">
            <h2 className="font-semibold text-gray-900 dark:text-white">
              Approved — ready to publish <span className="ml-2 text-gray-600">({approved.total})</span>
            </h2>
          </div>
          <div className="divide-y dark:divide-gray-700">
            {approved.items.map((a) => (
              <div key={a.id} tabIndex={0} onKeyDown={(e) => onApprovedKey(e, a.id)} className="flex flex-wrap items-center justify-between gap-2 p-4 outline-none focus-visible:bg-gray-50 dark:focus-visible:bg-gray-700/30">
                <div className="min-w-0">
                  <p className="truncate font-medium text-gray-900 dark:text-white">{a.title}</p>
                  <p className="text-xs text-gray-600">
                    <span className="mr-2 text-[10px] uppercase tracking-wide opacity-70">[p]ublish · [s]chedule</span>
                    {a.scheduled_at ? (
                      <span className="flex items-center gap-1"><Clock size={11} /> scheduled {new Date(a.scheduled_at).toLocaleString()}</span>
                    ) : (
                      'not scheduled'
                    )}
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  {scheduleFor === a.id ? (
                    <>
                      <input
                        type="datetime-local"
                        value={scheduleAt}
                        onChange={(e) => setScheduleAt(e.target.value)}
                        data-testid={`schedule-input-${a.id}`}
                        autoFocus
                        className="rounded-lg border px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-700 dark:text-white"
                      />
                      <button
                        onClick={() => scheduleMutation.mutate({ id: a.id, at: scheduleAt })}
                        disabled={!scheduleAt || scheduleMutation.isPending}
                        className="rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                      >
                        Set
                      </button>
                      <button onClick={() => setScheduleFor(null)} className="rounded-lg border px-2 py-1 text-xs text-gray-600 hover:bg-gray-100 dark:border-gray-600 dark:hover:bg-gray-700">
                        Cancel
                      </button>
                    </>
                  ) : (
                    <>
                      {can(role, 'publish') && (
                        <button
                          data-testid={`publish-${a.id}`}
                          onClick={() => publishMutation.mutate(a.id)}
                          disabled={publishMutation.isPending}
                          className="rounded-lg bg-green-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-green-700 disabled:opacity-50"
                        >
                          Publish now
                        </button>
                      )}
                      {can(role, 'schedule') && (
                        <button
                          data-testid={`schedule-${a.id}`}
                          onClick={() => setScheduleFor(a.id)}
                          className="flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs text-indigo-600 hover:bg-indigo-50 dark:border-gray-600 dark:text-indigo-400 dark:hover:bg-gray-700"
                        >
                          <Clock size={12} /> Schedule
                        </button>
                      )}
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Recently Published */}
      <section className="rounded-xl border bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800" data-testid="published-list">
        <div className="border-b p-4 dark:border-gray-700">
          <h2 className="font-semibold text-gray-900 dark:text-white">
            Recently Published <span className="ml-2 text-gray-600">({published?.total ?? 0})</span>
          </h2>
        </div>
        {!published?.items?.length ? (
          <div className="p-8 text-center text-sm text-gray-600">No published articles yet.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="ap-table w-full text-sm">
              <thead className="bg-gray-50 dark:bg-gray-700/50">
                <tr>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 dark:text-gray-700">Title</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 dark:text-gray-700">Site</th>
                  <th className="px-4 py-3 text-left font-medium text-gray-600 dark:text-gray-700">Published</th>
                </tr>
              </thead>
              <tbody className="divide-y dark:divide-gray-700">
                {published.items.map((a) => (
                  <tr key={a.id}>
                    <td data-label="Title" className="max-w-xs px-4 py-3 font-medium text-gray-900 dark:text-white"><p className="truncate">{a.title}</p></td>
                    <td data-label="Site" className="px-4 py-3">
                      <span className="rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-700 dark:bg-green-900/30 dark:text-green-300">{a.site}</span>
                    </td>
                    <td data-label="Published" className="px-4 py-3 text-xs text-gray-600">
                      <div className="flex items-center gap-1"><Clock size={11} />{a.published_at ? new Date(a.published_at).toLocaleDateString() : '—'}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

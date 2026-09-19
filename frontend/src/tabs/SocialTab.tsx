/** Social posts tab — list/create/approve/publish (spec §2.3). */
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle, Send } from 'lucide-react'
import { apiFetch } from '../api'
import { useAuth } from '../auth'
import { can } from '../roles'
import { useToast } from '../toast'

interface SocialPost {
  id: string
  site: string
  channel: 'facebook' | 'tiktok'
  body: string
  status: string
  published_at: string | null
  error_message: string | null
  analysis_job_id: string | null
  publish_ready?: boolean
  publish_blockers?: string[]
  created_at: string
}
interface SocialList {
  total: number
  items: SocialPost[]
}

const statusColor: Record<string, string> = {
  pending: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-700',
  approved: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300',
  published: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300',
  failed: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300',
  publishing: 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300',
  manual_required: 'bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-300',
  partial: 'bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-300',
}

export default function SocialTab() {
  const { role } = useAuth()
  const qc = useQueryClient()
  const [body, setBody] = useState('')
  const [channel, setChannel] = useState<'facebook' | 'tiktok'>('facebook')
  const [error, setError] = useState<string | null>(null)
  const toast = useToast()

  const { data, isLoading } = useQuery<SocialList>({
    queryKey: ['social_posts'],
    queryFn: () => apiFetch<SocialList>(`/api/v1/social/posts?limit=50`),
    refetchInterval: 30_000,
  })

  const invalidate = () => qc.invalidateQueries({ queryKey: ['social_posts'] })

  const createMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/social/posts`, {
        method: 'POST',
        body: JSON.stringify({ site: 'site_a', channel, body }),
      }),
    onSuccess: () => {
      setBody('')
      invalidate()
      toast('success', 'Social post created')
    },
    onError: (e: Error) => {
      setError(e.message)
      toast('error', e.message)
    },
  })
  const approveMutation = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/api/v1/social/posts/${id}/approve`, { method: 'PATCH' }),
    onSuccess: () => {
      invalidate()
      toast('success', 'Social post approved')
    },
    onError: (e: Error) => {
      setError(e.message)
      toast('error', e.message)
    },
  })
  const publishMutation = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/api/v1/social/posts/${id}/publish`, { method: 'POST' }),
    onSuccess: () => {
      invalidate()
      toast('success', 'Social post published')
    },
    onError: (e: Error) => {
      setError(e.message)
      toast('error', e.message)
    },
  })

  return (
    <div className="space-y-6" data-testid="social-tab">
      {error && (
        <div className="rounded-lg bg-red-50 px-4 py-2 text-sm text-red-600" role="alert">
          {error}
        </div>
      )}

      {can(role, 'create_keyword') && (
        <section className="rounded-xl border bg-white p-4 shadow-sm dark:border-gray-700 dark:bg-gray-800">
          <h2 className="mb-2 font-semibold text-gray-900 dark:text-white">New social post</h2>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={channel}
              onChange={(e) => setChannel(e.target.value as 'facebook' | 'tiktok')}
              data-testid="social-channel"
              className="rounded-lg border px-2 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-700 dark:text-white"
            >
              <option value="facebook">facebook</option>
              <option value="tiktok">tiktok (script — manual post)</option>
            </select>
            <input
              value={body}
              onChange={(e) => setBody(e.target.value)}
              placeholder="Post body…"
              data-testid="social-body"
              className="min-w-[240px] flex-1 rounded-lg border px-3 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-700 dark:text-white"
            />
            <button
              onClick={() => createMutation.mutate()}
              disabled={!body || createMutation.isPending}
              className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              Add to queue
            </button>
          </div>
        </section>
      )}

      <section className="rounded-xl border bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800" data-testid="social-list">
        <div className="border-b p-4 dark:border-gray-700">
          <h2 className="font-semibold text-gray-900 dark:text-white">
            Social queue <span className="ml-2 text-gray-600">({data?.total ?? 0})</span>
          </h2>
        </div>
        {isLoading ? (
          <div className="p-8 text-center text-sm text-gray-600">Loading…</div>
        ) : !data?.items?.length ? (
          <div className="p-8 text-center text-sm text-gray-600">No social posts yet.</div>
        ) : (
          <div className="divide-y dark:divide-gray-700">
            {data.items.map((p) => (
              <div key={p.id} className="flex flex-wrap items-center justify-between gap-2 p-4">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-gray-900 dark:text-white">{p.body}</p>
                  <p className="mt-0.5 flex items-center gap-2 text-xs text-gray-600">
                    <span className={`rounded-full px-2 py-0.5 ${statusColor[p.status] ?? statusColor.pending}`}>{p.status}</span>
                    {p.channel}
                    {p.analysis_job_id && <span className="text-indigo-600">· video analysis linked</span>}
                    {p.error_message && <span className="truncate text-red-400">· {p.error_message}</span>}
                    {p.publish_blockers?.length && ['approved', 'failed'].includes(p.status) && <span className="truncate text-amber-700">· blocked: {p.publish_blockers.join(', ')}</span>}
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  {can(role, 'approve') && ['pending', 'draft', 'review'].includes(p.status) && (
                    <button
                      data-testid={`social-approve-${p.id}`}
                      onClick={() => approveMutation.mutate(p.id)}
                      className="flex items-center gap-1 rounded-lg bg-green-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-green-700"
                    >
                      <CheckCircle size={12} /> Approve
                    </button>
                  )}
                  {can(role, 'publish') && ['approved', 'failed'].includes(p.status) && (
                    <button
                      data-testid={`social-publish-${p.id}`}
                      onClick={() => publishMutation.mutate(p.id)}
                      disabled={p.publish_ready === false || publishMutation.isPending}
                      title={p.publish_ready === false ? `Blocked: ${(p.publish_blockers ?? []).join(', ')}` : p.status === 'failed' ? 'Retry publish' : 'Publish'}
                      className="flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Send size={12} /> {p.status === 'failed' ? 'Retry' : 'Publish'}
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}

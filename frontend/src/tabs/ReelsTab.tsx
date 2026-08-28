/** Reels queue tab — list/create/approve/publish (spec §2.3). */
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle, Send } from 'lucide-react'
import { apiFetch } from '../api'
import { useAuth } from '../auth'
import { can } from '../roles'
import { useToast } from '../toast'

interface Reel {
  id: string
  clip_path: string
  caption: string
  status: string
  public_url: string | null
  ig_media_id: string | null
  fb_reel_id: string | null
  tiktok_publish_id?: string | null
  error_message: string | null
  created_at: string
}
interface ReelList {
  total: number
  items: Reel[]
}

const statusColor: Record<string, string> = {
  pending: 'bg-gray-100 text-gray-600 dark:bg-gray-700 dark:text-gray-700',
  ready: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300',
  uploading: 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300',
  published: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300',
  failed: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300',
}

export default function ReelsTab() {
  const { role } = useAuth()
  const qc = useQueryClient()
  const [clipPath, setClipPath] = useState('')
  const [caption, setCaption] = useState('')
  const [error, setError] = useState<string | null>(null)
  const toast = useToast()

  const { data, isLoading } = useQuery<ReelList>({
    queryKey: ['reels_queue'],
    queryFn: () => apiFetch<ReelList>(`/api/v1/reels?limit=50`),
    refetchInterval: 30_000,
  })

  const invalidate = () => qc.invalidateQueries({ queryKey: ['reels_queue'] })

  const createMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/api/v1/reels`, {
        method: 'POST',
        body: JSON.stringify({ clip_path: clipPath, caption }),
      }),
    onSuccess: () => {
      setClipPath('')
      setCaption('')
      invalidate()
      toast('success', 'Reel added to queue')
    },
    onError: (e: Error) => {
      setError(e.message)
      toast('error', e.message)
    },
  })
  const approveMutation = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/reels/${id}/approve`, { method: 'PATCH' }),
    onSuccess: () => {
      invalidate()
      toast('success', 'Reel approved')
    },
    onError: (e: Error) => {
      setError(e.message)
      toast('error', e.message)
    },
  })
  const publishMutation = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/reels/${id}/publish`, { method: 'POST' }),
    onSuccess: () => {
      invalidate()
      toast('success', 'Reel published')
    },
    onError: (e: Error) => {
      setError(e.message)
      toast('error', e.message)
    },
  })

  return (
    <div className="space-y-6" data-testid="reels-tab">
      {error && (
        <div className="rounded-lg bg-red-50 px-4 py-2 text-sm text-red-600" role="alert">
          {error}
        </div>
      )}

      {can(role, 'create_keyword') && (
        <section className="rounded-xl border bg-white p-4 shadow-sm dark:border-gray-700 dark:bg-gray-800">
          <h2 className="mb-2 font-semibold text-gray-900 dark:text-white">New reel</h2>
          <div className="flex flex-wrap items-center gap-2">
            <input
              value={clipPath}
              onChange={(e) => setClipPath(e.target.value)}
              placeholder="clips/my_clip.mp4"
              data-testid="reel-path"
              className="min-w-[200px] rounded-lg border px-3 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-700 dark:text-white"
            />
            <input
              value={caption}
              onChange={(e) => setCaption(e.target.value)}
              placeholder="caption #reels"
              data-testid="reel-caption"
              className="min-w-[240px] flex-1 rounded-lg border px-3 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-700 dark:text-white"
            />
            <button
              onClick={() => createMutation.mutate()}
              disabled={!clipPath || createMutation.isPending}
              className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              Add to queue
            </button>
          </div>
        </section>
      )}

      <section className="rounded-xl border bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800" data-testid="reels-list">
        <div className="border-b p-4 dark:border-gray-700">
          <h2 className="font-semibold text-gray-900 dark:text-white">
            Reels queue <span className="ml-2 text-gray-600">({data?.total ?? 0})</span>
          </h2>
        </div>
        {isLoading ? (
          <div className="p-8 text-center text-sm text-gray-600">Loading…</div>
        ) : !data?.items?.length ? (
          <div className="p-8 text-center text-sm text-gray-600">No reels queued.</div>
        ) : (
          <div className="divide-y dark:divide-gray-700">
            {data.items.map((r) => (
              <div key={r.id} className="flex flex-wrap items-center justify-between gap-2 p-4">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-gray-900 dark:text-white">{r.clip_path}</p>
                  <p className="mt-0.5 flex items-center gap-2 text-xs text-gray-600">
                    <span className={`rounded-full px-2 py-0.5 ${statusColor[r.status] ?? statusColor.pending}`}>{r.status}</span>
                    <span className="truncate">{r.caption}</span>
                    {r.error_message && <span className="truncate text-red-400">· {r.error_message}</span>}
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  {can(role, 'approve') && r.status === 'pending' && (
                    <button
                      data-testid={`reel-approve-${r.id}`}
                      onClick={() => approveMutation.mutate(r.id)}
                      className="flex items-center gap-1 rounded-lg bg-green-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-green-700"
                    >
                      <CheckCircle size={12} /> Approve
                    </button>
                  )}
                  {can(role, 'publish') && r.status === 'ready' && (
                    <button
                      data-testid={`reel-publish-${r.id}`}
                      onClick={() => publishMutation.mutate(r.id)}
                      className="flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-blue-700"
                    >
                      <Send size={12} /> Publish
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

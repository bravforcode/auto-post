/** Durable Social Video Reader jobs with an evidence-first timeline. */
import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle, Clock3, FilePlus2, Play, ShieldCheck } from 'lucide-react'
import { apiFetch } from '../api'
import { useAuth } from '../auth'
import { can } from '../roles'
import { useToast } from '../toast'
import { AnalysisReadiness, type AnalysisReadinessResult } from '../components/AnalysisReadiness'
import { CoverageBadge, type Coverage } from '../components/CoverageBadge'

type JobStatus = 'queued' | 'running' | 'completed' | 'partial' | 'failed' | 'blocked_public_access' | 'requires_user_action'

interface Evidence {
  id: string
  kind: string
  source: string
  verification: string
  confidence: number
  text?: string | null
  start_sec?: number | null
  end_sec?: number | null
}

interface TimelineEvent {
  id: string
  start_sec: number
  end_sec?: number | null
  kind: string
  text?: string | null
  evidence_ids: string[]
}

interface TranscriptSegment {
  start_sec: number
  end_sec?: number | null
  text: string
  speaker?: string | null
  evidence_ids: string[]
}

interface TranscriptResult {
  status: string
  language?: string | null
  text: string
  segments: TranscriptSegment[]
  speaker_segmentation?: Record<string, unknown>
  coverage?: Coverage | null
}

interface VisualFrame {
  timestamp_sec: number
  frame_index?: number | null
  ocr_text?: string | null
  evidence_ids: string[]
}

interface VisualResult {
  status: string
  frames: VisualFrame[]
  frame_sampling?: Record<string, unknown> | null
  coverage?: Coverage | null
}

interface AnalysisJob {
  id: string
  source_url: string
  mode: string
  status: JobStatus
  allow_cloud_media: boolean
  allow_transcript_egress: boolean
  save_media: boolean
  options: Record<string, unknown>
  result: {
    analysis?: { summary?: string | null; hook?: string | null; call_to_action?: string | null }
    transcript?: TranscriptResult
    translated_transcript?: { status?: string; text?: string | null; target_language?: string | null } | null
    visual_analysis?: VisualResult
    coverage?: Record<string, Coverage>
    timeline?: TimelineEvent[]
    evidence?: Evidence[]
    limitations?: string[]
  } | null
  readiness?: AnalysisReadinessResult | null
  error_message: string | null
  attempt_count: number
  human_review_status: string
  analysis_review_status: string
  analysis_reviewed_by?: string | null
  analysis_result_hash?: string | null
  dispatch?: { dispatched?: boolean; error?: string } | null
  created_at: string
  completed_at: string | null
}

interface JobList { total: number; items: AnalysisJob[] }

const statusColor: Record<string, string> = {
  queued: 'bg-gray-100 text-gray-700',
  running: 'bg-amber-100 text-amber-800',
  completed: 'bg-green-100 text-green-800',
  partial: 'bg-orange-100 text-orange-800',
  failed: 'bg-red-100 text-red-800',
  blocked_public_access: 'bg-red-100 text-red-800',
  requires_user_action: 'bg-purple-100 text-purple-800',
}

function stamp(value: number) {
  const total = Math.max(0, Math.floor(value))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

export default function VideoAnalysisTab() {
  const { role } = useAuth()
  const toast = useToast()
  const qc = useQueryClient()
  const [url, setUrl] = useState('')
  const [mode, setMode] = useState<'fast' | 'deep' | 'forensic'>('deep')
  const [allowCloudMedia, setAllowCloudMedia] = useState(false)
  const [saveMedia, setSaveMedia] = useState(false)
  const [allowTranscriptEgress, setAllowTranscriptEgress] = useState(false)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [probeProvider, setProbeProvider] = useState('local')
  const [confirmProbe, setConfirmProbe] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const jobs = useQuery<JobList>({
    queryKey: ['video_analysis_jobs'],
    queryFn: () => apiFetch<JobList>('/api/v1/video-analysis/jobs?limit=50'),
    refetchInterval: 30_000,
  })
  useEffect(() => {
    if (!selectedId && jobs.data?.items[0]) setSelectedId(jobs.data.items[0].id)
  }, [jobs.data?.items, selectedId])
  const selectedDetail = useQuery<AnalysisJob>({
    queryKey: ['video_analysis_job', selectedId],
    queryFn: () => apiFetch<AnalysisJob>(`/api/v1/video-analysis/jobs/${selectedId}`),
    enabled: Boolean(selectedId),
    refetchInterval: (query) => ['queued', 'running'].includes(query.state.data?.status ?? '') ? 5_000 : false,
  })
  const selected = useMemo(
    () => selectedDetail.data ?? jobs.data?.items.find((item) => item.id === selectedId) ?? jobs.data?.items[0] ?? null,
    [jobs.data?.items, selectedDetail.data, selectedId],
  )

  const invalidate = () => qc.invalidateQueries({ queryKey: ['video_analysis_jobs'] })
  const invalidateSelected = () => selectedId && qc.invalidateQueries({ queryKey: ['video_analysis_job', selectedId] })
  const create = useMutation({
    mutationFn: () => apiFetch<AnalysisJob>('/api/v1/video-analysis/jobs', {
      method: 'POST',
      body: JSON.stringify({
        url,
        mode,
        options: {
          allow_cloud_media: allowCloudMedia,
          save_media: saveMedia,
          allow_transcript_egress: allowTranscriptEgress,
          visual_scan: mode === 'forensic' ? 'full_frame' : 'scene_change',
          frame_rate: mode === 'forensic' ? 60 : 30,
          max_scan_frames: mode === 'forensic' ? 3600 : 600,
          transcribe: true,
          analyze_visuals: true,
          translate_to: 'th',
          check_claims: true,
          redact_pii: true,
          browser_fallback: true,
        },
      }),
    }),
    onSuccess: (job) => {
      setUrl('')
      setSelectedId(job.id)
      invalidate(); qc.invalidateQueries({ queryKey: ['video_analysis_job', job.id] })
      toast('success', 'Analysis job queued')
    },
    onError: (e: Error) => { setError(e.message); toast('error', e.message) },
  })
  const retry = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/video-analysis/jobs/${id}/retry`, { method: 'POST' }),
    onSuccess: () => { invalidate(); invalidateSelected(); toast('success', 'Job re-queued') },
    onError: (e: Error) => { setError(e.message); toast('error', e.message) },
  })
  const draft = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/video-analysis/jobs/${id}/draft`, {
      method: 'POST',
      body: JSON.stringify({ site: 'site_a', channel: 'tiktok' }),
    }),
    onSuccess: () => { invalidate(); invalidateSelected(); toast('success', 'Draft created; approver review is required') },
    onError: (e: Error) => { setError(e.message); toast('error', e.message) },
  })
  const review = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: 'approved' | 'rejected' }) => apiFetch<AnalysisJob>(`/api/v1/video-analysis/jobs/${id}/review`, {
      method: 'PATCH',
      body: JSON.stringify({ decision }),
    }),
    onSuccess: () => { invalidate(); invalidateSelected(); toast('success', 'Evidence review saved') },
    onError: (e: Error) => { setError(e.message); toast('error', e.message) },
  })
  const probe = useMutation({
    mutationFn: () => apiFetch('/api/v1/video-analysis/provider-probe', {
      method: 'POST',
      body: JSON.stringify({ provider: probeProvider, confirm_live: true, include_media: false }),
    }),
    onSuccess: () => toast('success', 'Live provider probe returned; inspect its status'),
    onError: (e: Error) => { setError(e.message); toast('error', e.message) },
  })

  const timeline = selected?.result?.timeline ?? []
  const evidenceById = new Map((selected?.result?.evidence ?? []).map((item) => [item.id, item]))

  return (
    <div className="space-y-6" data-testid="video-analysis-tab">
      {error && <div className="rounded-lg bg-red-50 px-4 py-2 text-sm text-red-700" role="alert">{error}</div>}

      {can(role, 'edit_draft') && (
        <section className="rounded-xl border bg-white p-4 shadow-sm dark:border-gray-700 dark:bg-gray-800">
          <div className="mb-3 flex items-center gap-2">
            <ShieldCheck size={16} className="text-blue-600" />
            <h2 className="font-semibold text-gray-900 dark:text-white">Evidence-first video analysis</h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              value={url}
              onChange={(event) => setUrl(event.target.value)}
              placeholder="Public TikTok / YouTube / Instagram URL"
              data-testid="video-analysis-url"
              className="min-w-[280px] flex-1 rounded-lg border px-3 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-700 dark:text-white"
            />
            <select value={mode} onChange={(event) => setMode(event.target.value as typeof mode)} className="rounded-lg border px-2 py-1.5 text-sm dark:border-gray-600 dark:bg-gray-700 dark:text-white" aria-label="analysis mode">
              <option value="fast">fast</option>
              <option value="deep">deep</option>
              <option value="forensic">forensic · bounded 60fps</option>
            </select>
            <button onClick={() => create.mutate()} disabled={!url.trim() || create.isPending} className="flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50">
              <Play size={13} /> Analyze
            </button>
          </div>
          <div className="mt-3 flex flex-wrap gap-4 text-xs text-gray-600 dark:text-gray-300">
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={allowCloudMedia} onChange={(event) => setAllowCloudMedia(event.target.checked)} /> allow_cloud_media (raw upload consent)</label>
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={saveMedia} onChange={(event) => setSaveMedia(event.target.checked)} /> save_media (permanent retention)</label>
            <label className="flex items-center gap-1.5"><input data-testid="video-analysis-transcript-egress" type="checkbox" checked={allowTranscriptEgress} onChange={(event) => setAllowTranscriptEgress(event.target.checked)} /> I explicitly authorize redacted transcript text egress</label>
          </div>
          <p className="mt-2 text-xs text-gray-500">Public-only. Login/CAPTCHA bypass is never attempted. Local worker may be offline; queued jobs remain durable.</p>
        </section>
      )}

      {can(role, 'approve') && (
        <section className="rounded-xl border bg-white p-4 shadow-sm dark:border-gray-700 dark:bg-gray-800">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-semibold text-gray-900 dark:text-white">Opt-in live provider probe</span>
            <select value={probeProvider} onChange={(event) => setProbeProvider(event.target.value)} className="rounded-lg border px-2 py-1 dark:border-gray-600 dark:bg-gray-700 dark:text-white" aria-label="probe provider">
              <option value="local">local</option><option value="gemini">gemini</option><option value="openai">openai</option>
            </select>
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={confirmProbe} onChange={(event) => setConfirmProbe(event.target.checked)} /> I authorize a live text-only probe</label>
            <button onClick={() => probe.mutate()} disabled={!confirmProbe || probe.isPending} className="rounded-lg border px-2.5 py-1 text-gray-700 hover:bg-gray-100 disabled:opacity-50 dark:border-gray-600 dark:text-gray-200">Probe</button>
          </div>
        </section>
      )}

      <section className="grid gap-6 lg:grid-cols-[minmax(240px,0.8fr)_minmax(0,2fr)]">
        <div className="rounded-xl border bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800" data-testid="video-analysis-job-list">
          <div className="border-b p-4 dark:border-gray-700"><h2 className="font-semibold text-gray-900 dark:text-white">Jobs ({jobs.data?.total ?? 0})</h2></div>
          {jobs.isLoading ? <div className="p-6 text-sm text-gray-600">Loading…</div> : !jobs.data?.items.length ? <div className="p-6 text-sm text-gray-600">No analysis jobs.</div> : (
            <div className="divide-y dark:divide-gray-700">
              {jobs.data.items.map((job) => (
                <button key={job.id} onClick={() => setSelectedId(job.id)} className={`block w-full p-3 text-left hover:bg-gray-50 dark:hover:bg-gray-700 ${selected?.id === job.id ? 'bg-blue-50 dark:bg-gray-700' : ''}`}>
                  <div className="flex items-center justify-between gap-2"><span className={`rounded-full px-2 py-0.5 text-xs ${statusColor[job.status] ?? 'bg-gray-100 text-gray-700'}`}>{job.status}</span><span className="text-[11px] text-gray-500">{job.mode}</span></div>
                  <p className="mt-1 truncate text-xs text-gray-700 dark:text-gray-200">{job.source_url}</p>
                  <p className="mt-1 text-[11px] text-gray-500">attempt {job.attempt_count} · {new Date(job.created_at).toLocaleString()}</p>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="space-y-4">
          {!selected ? <div className="rounded-xl border bg-white p-8 text-center text-sm text-gray-600 dark:border-gray-700 dark:bg-gray-800">Select a job to inspect evidence.</div> : (
            <>
              <section className="rounded-xl border bg-white p-4 shadow-sm dark:border-gray-700 dark:bg-gray-800">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div><h2 className="font-semibold text-gray-900 dark:text-white">{selected.result?.analysis?.hook || 'Analysis detail'}</h2><p className="mt-1 break-all text-xs text-gray-500">{selected.source_url}</p></div>
                  <div className="flex gap-2">
                    {['failed', 'partial', 'requires_user_action', 'blocked_public_access'].includes(selected.status) && can(role, 'edit_draft') && <button onClick={() => retry.mutate(selected.id)} className="rounded-lg border px-2.5 py-1 text-xs dark:border-gray-600 dark:text-gray-200">Retry</button>}
                    {['completed', 'partial'].includes(selected.status) && can(role, 'edit_draft') && <button onClick={() => draft.mutate(selected.id)} className="flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1 text-xs text-white"><FilePlus2 size={12} /> Draft for approval</button>}
                  </div>
                </div>
                {selected.result?.analysis?.summary && <p className="mt-3 text-sm text-gray-700 dark:text-gray-200">{selected.result.analysis.summary}</p>}
                {selected.error_message && <p className="mt-3 rounded bg-red-50 p-2 text-xs text-red-700">{selected.error_message}</p>}
                <div className="mt-3 flex flex-wrap gap-3 text-xs text-gray-500"><span>{selected.allow_cloud_media ? 'cloud media consented' : 'local/raw-media cloud upload blocked'}</span><span>{selected.allow_transcript_egress ? 'transcript egress consented' : 'transcript egress blocked'}</span><span>{selected.save_media ? 'retention requested' : 'temporary media'}</span><span>editorial review: {selected.human_review_status}</span><span>evidence review: {selected.analysis_review_status}</span></div>
                <div className="mt-3"><AnalysisReadiness status={selected.status} analysisReviewStatus={selected.analysis_review_status} readiness={selected.readiness} canReview={can(role, 'approve')} reviewPending={review.isPending} onReview={(decision) => review.mutate({ id: selected.id, decision })} /></div>
                {selected.result?.coverage && <div className="mt-3 flex flex-wrap gap-2"><CoverageBadge stage="frames" coverage={selected.result.coverage.frames} /><CoverageBadge stage="ocr" coverage={selected.result.coverage.ocr ?? selected.result.visual_analysis?.coverage?.ocr as Coverage | undefined} /><CoverageBadge stage="vision" coverage={selected.result.coverage.vision ?? selected.result.visual_analysis?.coverage?.vision as Coverage | undefined} /><CoverageBadge stage="transcript" coverage={selected.result.coverage.transcript ?? selected.result.transcript?.coverage} /></div>}
              </section>

              {selected.result?.transcript && <section className="rounded-xl border bg-white p-4 shadow-sm dark:border-gray-700 dark:bg-gray-800"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold text-gray-900 dark:text-white">Transcript</h3><span className="text-xs text-gray-500">{selected.result.transcript.status}{selected.result.transcript.language ? ` · ${selected.result.transcript.language}` : ''}</span></div>{role === 'viewer' ? <p className="mt-3 rounded bg-gray-100 p-3 text-xs text-gray-600">Transcript text is hidden for viewer role. Ask an approver for the reviewed evidence.</p> : <>{selected.result.transcript.text && <p className="mt-3 whitespace-pre-wrap text-sm text-gray-700 dark:text-gray-200">{selected.result.transcript.text}</p>}{selected.result.translated_transcript?.text && <div className="mt-3 rounded-lg bg-blue-50 p-3 text-sm text-blue-950"><div className="mb-1 text-xs font-semibold">Thai translation</div><p className="whitespace-pre-wrap">{selected.result.translated_transcript.text}</p></div>}{selected.result.transcript.segments.length > 0 && <div className="mt-3 divide-y rounded-lg border dark:divide-gray-700 dark:border-gray-700">{selected.result.transcript.segments.slice(0, 80).map((segment, index) => <div key={`${segment.start_sec}-${index}`} className="flex gap-3 p-2 text-xs"><span className="min-w-[48px] font-mono text-blue-700">{stamp(segment.start_sec)}</span><span className="text-gray-800 dark:text-gray-100">{segment.speaker ? `[${segment.speaker}] ` : ''}{segment.text}</span></div>)}</div>}</>}</section>}

              {selected.result?.visual_analysis && <section className="rounded-xl border bg-white p-4 shadow-sm dark:border-gray-700 dark:bg-gray-800"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold text-gray-900 dark:text-white">Frame / OCR observations</h3><span className="text-xs text-gray-500">{selected.result.visual_analysis.status} · {selected.result.visual_analysis.frames.length} frames</span></div>{selected.result.visual_analysis.frames.length > 0 && <div className="mt-3 grid gap-2 sm:grid-cols-2">{selected.result.visual_analysis.frames.slice(0, 48).map((frame, index) => <div key={`${frame.timestamp_sec}-${index}`} className="rounded-lg border p-2 text-xs dark:border-gray-700"><div className="font-mono text-blue-700">{stamp(frame.timestamp_sec)}{frame.frame_index ? ` · frame ${frame.frame_index}` : ''}</div><p className="mt-1 text-gray-700 dark:text-gray-200">{frame.ocr_text || 'No OCR text returned.'}</p></div>)}</div>}</section>}

              <section className="rounded-xl border bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800" data-testid="evidence-timeline">
                <div className="border-b p-4 dark:border-gray-700"><h3 className="flex items-center gap-2 font-semibold text-gray-900 dark:text-white"><Clock3 size={15} /> Evidence timeline ({timeline.length})</h3></div>
                {!timeline.length ? <div className="p-6 text-sm text-gray-600">No timestamped evidence was returned.</div> : <div className="divide-y dark:divide-gray-700">{timeline.map((event) => (
                  <div key={event.id} className="p-4"><div className="flex items-start gap-3"><span className="min-w-[48px] font-mono text-xs text-blue-700">{stamp(event.start_sec)}</span><div className="min-w-0 flex-1"><p className="text-sm text-gray-800 dark:text-gray-100">{event.text || `[${event.kind}]`}</p><p className="mt-1 text-[11px] text-gray-500">{event.kind} · {event.evidence_ids.map((id) => evidenceById.get(id)?.kind || id).join(', ') || 'no linked evidence id'}</p></div></div></div>
                ))}</div>}
              </section>

              <section className="rounded-xl border bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800"><div className="border-b p-4 dark:border-gray-700"><h3 className="font-semibold text-gray-900 dark:text-white">Evidence records ({selected.result?.evidence?.length ?? 0})</h3></div><div className="divide-y dark:divide-gray-700">{(selected.result?.evidence ?? []).slice(0, 80).map((item) => <div key={item.id} className="p-3 text-xs"><div className="flex flex-wrap gap-2 text-gray-500"><span>{item.id}</span><span>{item.kind}</span><span>{item.verification}</span><span>confidence {item.confidence}</span></div>{item.text && <p className="mt-1 text-gray-800 dark:text-gray-100">{item.text}</p>}</div>)}</div></section>
              {selected.result?.limitations?.length ? <div className="rounded-lg bg-amber-50 p-3 text-xs text-amber-900"><div className="mb-1 flex items-center gap-1 font-semibold"><AlertTriangle size={13} /> Limitations</div><ul className="list-disc space-y-1 pl-4">{selected.result.limitations.map((item) => <li key={item}>{item}</li>)}</ul></div> : <div className="flex items-center gap-2 text-xs text-green-700"><CheckCircle size={13} /> No limitations were returned by the worker.</div>}
            </>
          )}
        </div>
      </section>
    </div>
  )
}

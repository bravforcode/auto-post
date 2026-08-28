/** API helper — injects Bearer token from localStorage on every call.
 *
 * Backend wiring for Vercel: when `VITE_API_BASE` is set (e.g.
 * `https://auto-post-api.onrender.com`), requests to `/api/...`
 * are prefixed with it. Otherwise they stay relative so the Vite
 * dev proxy (`vite.config.ts` → localhost:8000) and Vercel rewrites
 * can handle them. This makes `vibescity.live` work both before and
 * after the backend is deployed to a public host.
 */
const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, '') ?? ''

function resolveUrl(url: string): string {
  if (url.startsWith('/api/') && API_BASE) return `${API_BASE}${url}`
  return url
}

export function getToken(): string | null {
  return localStorage.getItem('ap_token')
}

export async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const token = getToken()
  const res = await fetch(resolveUrl(url), {
    ...init, // spread caller init FIRST so our computed headers can't be clobbered by it
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init?.headers,
    },
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || res.statusText)
  }
  return res.json() as Promise<T>
}

/** API helper — injects Bearer token from localStorage on every call. */

export function getToken(): string | null {
  return localStorage.getItem('ap_token')
}

export async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const token = getToken()
  const res = await fetch(url, {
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

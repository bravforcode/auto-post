/** Auth context — JWT in localStorage; role decoded from token (spec §2.1). */
import { createContext, useCallback, useContext, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { roleFromToken } from './roles'
import type { Role } from './roles'

const TOKEN_KEY = 'ap_token'

interface AuthState {
  token: string | null
  role: Role | null
  signInDev: (email: string, role: Role) => Promise<void>
  signInPaste: (token: string) => void
  signOut: () => void
}

const AuthCtx = createContext<AuthState>({
  token: null,
  role: null,
  signInDev: async () => {},
  signInPaste: () => {},
  signOut: () => {},
})

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_KEY))

  const signInDev = useCallback(async (email: string, role: Role) => {
    const res = await fetch('/api/v1/auth/token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, role }),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }))
      throw new Error(err.detail || 'failed to issue token')
    }
    const data = (await res.json()) as { access_token: string }
    localStorage.setItem(TOKEN_KEY, data.access_token)
    setToken(data.access_token)
  }, [])

  const signInPaste = useCallback((t: string) => {
    localStorage.setItem(TOKEN_KEY, t)
    setToken(t)
  }, [])

  const signOut = useCallback(() => {
    localStorage.removeItem(TOKEN_KEY)
    setToken(null)
  }, [])

  const value = useMemo<AuthState>(
    () => ({ token, role: token ? roleFromToken(token) : null, signInDev, signInPaste, signOut }),
    [token, signInDev, signInPaste, signOut],
  )
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>
}

export function useAuth() {
  return useContext(AuthCtx)
}

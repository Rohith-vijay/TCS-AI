import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, refreshAccess, setUnauthorizedHandler, tokens, type Me, type Role } from './api/client'

type AuthState = {
  me: Me | null
  loading: boolean
  login: (email: string, password: string) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(Boolean(tokens.csrf))
  const qc = useQueryClient()

  useEffect(() => {
    setUnauthorizedHandler(() => setMe(null))
    if (!tokens.csrf) return
    // page reload: the access token was only in memory, so get a new one from the refresh cookie
    refreshAccess()
      .then((ok) => (ok ? api<Me>('/auth/me').then(setMe) : tokens.clear()))
      .catch(() => tokens.clear())
      .finally(() => setLoading(false))
  }, [])

  const login = useCallback(async (email: string, password: string) => {
    const t = await api<{ access_token: string; csrf_token: string }>('/auth/login', {
      method: 'POST',
      json: { email, password },
    })
    tokens.set(t.access_token, t.csrf_token)
    setMe(await api<Me>('/auth/me'))
  }, [])

  const logout = useCallback(async () => {
    try {
      await api('/auth/logout', { method: 'POST', json: {} })
    } catch {
      /* token may already be expired */
    }
    tokens.clear()
    qc.clear()
    setMe(null)
  }, [qc])

  return <AuthContext.Provider value={{ me, loading, login, logout }}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth outside AuthProvider')
  return ctx
}

export function hasRole(me: Me | null, roles: readonly Role[]) {
  return Boolean(me && roles.includes(me.role))
}

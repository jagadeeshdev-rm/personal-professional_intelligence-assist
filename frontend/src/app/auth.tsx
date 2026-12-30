// Identity only (who is logged in). No personal/professional data lives here.
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../shared/api'

export type AccountType = 'personal' | 'professional'
export type Me = { id: number; email: string; full_name: string; account_type: AccountType | null }
type Ctx = { me: Me | null; loading: boolean; refresh: () => Promise<void>; logout: () => Promise<void> }
const AuthCtx = createContext<Ctx>(null!)
export const useAuth = () => useContext(AuthCtx)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(true)
  const qc = useQueryClient()
  const refresh = async () => {
    try { setMe(await api<Me>('/me/')) } catch { setMe(null) } finally { setLoading(false) }
  }
  const logout = async () => {
    await api('/auth/logout/', { method: 'POST' })
    qc.clear() // drop every cached private query on logout
    setMe(null)
  }
  useEffect(() => { void refresh() }, [])
  return <AuthCtx.Provider value={{ me, loading, refresh, logout }}>{children}</AuthCtx.Provider>
}

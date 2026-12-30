// Keeps the open app fresh with no clicks: background auto-sync, due-reminder tick, live refresh, in-app popups.
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { api } from './api'
import { useDialogs } from './Dialogs'

type Notice = { id: number; type: string; title: string; body: string; read: boolean }

export function useLive(kind: 'personal' | 'professional') {
  const qc = useQueryClient()
  const { toast } = useDialogs()
  const seen = useRef<Set<number> | null>(null)

  // Auto-sync: the server only really syncs connections that are stale (>= 2 min), so this is cheap.
  useEffect(() => {
    let stop = false
    const run = async () => {
      if (stop || document.hidden) return
      try {
        const r = await api<{ started: number }>(`/${kind}/connections/sync-all/`, { method: 'POST', json: {} })
        if (r.started) {
          // results land a few seconds later; refresh a couple of times so new tasks/routines/counts appear unprompted
          for (const ms of [4000, 12000, 25000]) setTimeout(() => { if (!stop) void qc.invalidateQueries() }, ms)
        }
      } catch { /* offline or not allowed: next tick retries */ }
    }
    void run()
    const t = setInterval(run, 120_000)
    const vis = () => { if (!document.hidden) void run() }
    document.addEventListener('visibilitychange', vis)
    return () => { stop = true; clearInterval(t); document.removeEventListener('visibilitychange', vis) }
  }, [kind, qc])

  // Reminder tick (personal) every minute + live refresh of all data every 30s.
  useEffect(() => {
    const tick = () => { if (!document.hidden && kind === 'personal') void api('/notifications/tick/', { method: 'POST', json: {} }).catch(() => undefined) }
    tick()
    const t = setInterval(tick, 60_000)
    const r = setInterval(() => { if (!document.hidden) void qc.invalidateQueries() }, 30_000)
    return () => { clearInterval(t); clearInterval(r) }
  }, [kind, qc])

  // In-app popup for each new unread notification (reminders, due alerts, schedule changes).
  const q = useQuery({
    queryKey: [kind, 'notifications'], refetchInterval: 20_000,
    queryFn: () => api<{ unread: number; results: Notice[] }>('/notifications/'),
  })
  useEffect(() => {
    const list = q.data?.results
    if (!list) return
    if (seen.current === null) { seen.current = new Set(list.map((n) => n.id)); return }
    for (const n of list) {
      if (!seen.current.has(n.id)) {
        seen.current.add(n.id)
        if (!n.read) toast(n.title, n.body || undefined, n.type === 'reminder' || n.type === 'task_due' || n.type === 'routine_start' ? 'alert' : 'info')
      }
    }
  }, [q.data, toast])
}

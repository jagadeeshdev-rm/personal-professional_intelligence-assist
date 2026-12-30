import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../shared/api'
import { type Notice, NotificationsView } from '../shared/NotificationsView'

const KEY = ['professional', 'notifications']

export function ProfessionalNotifications() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: KEY, queryFn: () => api<{ unread: number; results: Notice[] }>('/notifications/') })
  const refresh = () => qc.invalidateQueries({ queryKey: KEY })
  return (
    <NotificationsView
      items={q.data?.results ?? []}
      unread={q.data?.unread ?? 0}
      onRead={(id) => { api(`/notifications/${id}/read/`, { method: 'POST', json: {} }).then(refresh) }}
      onReadAll={() => { api('/notifications/read-all/', { method: 'POST', json: {} }).then(refresh) }}
    />
  )
}

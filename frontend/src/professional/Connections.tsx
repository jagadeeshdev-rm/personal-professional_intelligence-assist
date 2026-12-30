import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { ApiError, api } from '../shared/api'
import { type Connection, ConnectionsView } from '../shared/ConnectionsView'

const BASE = '/professional/connections'

export function ProfessionalConnections() {
  const qc = useQueryClient()
  const [params] = useSearchParams()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const list = useQuery({ queryKey: ['professional-connections'], queryFn: () => api<Connection[]>(`${BASE}/`) })
  const msg = (e: unknown) => (e instanceof ApiError ? String(e.body.code ?? e.message) : 'Request failed')
  const connected = params.get('connected')
  const failure = params.get('connection_error')

  return (
    <ConnectionsView
      title="Professional connections"
      connections={list.data ?? []}
      error={error || (failure ? `Connection failed: ${failure}` : list.isError ? 'Could not load connections' : '')}
      notice={connected ? `Connected ${connected}. First sync is running.` : ''}
      busy={busy}
      onConnect={async (provider, services) => {
        setBusy(true); setError('')
        try {
          const r = await api<{ authorization_url: string }>(`${BASE}/${provider}/start/`, { method: 'POST', json: { services } })
          window.location.assign(r.authorization_url)
        } catch (e) { setError(msg(e) === 'provider_not_configured' ? 'This provider is not configured on the server yet.' : msg(e)); setBusy(false) }
      }}
      onSync={async (id) => { try { await api(`${BASE}/${id}/sync/`, { method: 'POST', json: {} }); setTimeout(() => qc.invalidateQueries({ queryKey: ['professional-connections'] }), 1500) } catch (e) { setError(msg(e)) } }}
      onDisconnect={async (id, del) => { try { await api(`${BASE}/${id}/${del ? '?delete_data=true' : ''}`, { method: 'DELETE' }); qc.invalidateQueries({ queryKey: ['professional-connections'] }) } catch (e) { setError(msg(e)) } }}
    />
  )
}

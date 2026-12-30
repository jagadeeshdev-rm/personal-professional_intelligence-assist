import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError, api } from '../shared/api'
import { Card } from '../shared/Card'
import { type Proposal, ProposalsView } from '../shared/ProposalsView'

type Briefing = { summary: string; generated_by: string; facts: { tasks: { title: string }[]; events: { title: string; start_at: string }[] } }
const KEY = ['personal', 'ai']

export function PersonalSuggestions() {
  const qc = useQueryClient()
  const [error, setError] = useState('')
  const list = useQuery({ queryKey: [...KEY, 'proposals'], queryFn: () => api<Proposal[]>('/ai/proposals/') })
  const rule = useQuery({ queryKey: [...KEY, 'settings'], queryFn: () => api<{ auto_create_tasks: boolean }>('/ai/settings/') })
  const brief = useQuery({ queryKey: [...KEY, 'briefing'], queryFn: () => api<Briefing>('/ai/briefing/') })
  const refresh = () => qc.invalidateQueries({ queryKey: KEY })
  const fail = (e: unknown) => setError(e instanceof ApiError ? String(e.body.code ?? e.message) : 'Request failed')
  const toggle = useMutation({
    mutationFn: (on: boolean) => api('/ai/settings/', { method: 'PUT', json: { auto_create_tasks: on } }),
    onSuccess: refresh, onError: fail,
  })

  return (
    <div className="space-y-4">
      <Card title="Today's briefing">
        {brief.data ? <p className="text-sm">{brief.data.summary} <span className="text-xs text-slate-400">({brief.data.generated_by === 'ai' ? 'AI-written from your data' : 'summary'})</span></p> : <p className="text-sm text-slate-500">Loading…</p>}
      </Card>
      <ProposalsView
        title="AI suggestions"
        proposals={list.data ?? []}
        error={error || (list.isError ? 'Could not load suggestions' : '')}
        canApprove
        onApprove={(id) => { setError(''); api(`/ai/proposals/${id}/approve/`, { method: 'POST', json: {} }).then(refresh).catch(fail) }}
        onReject={(id, reason) => { api(`/ai/proposals/${id}/reject/`, { method: 'POST', json: { reason } }).then(refresh).catch(fail) }}
        footer={(
          <label className="mt-4 flex items-center gap-2 text-sm">
            <input type="checkbox" checked={rule.data?.auto_create_tasks ?? false} onChange={(e) => toggle.mutate(e.target.checked)} />
            Automatically create tasks for high-confidence, unambiguous requests (you can still delete them)
          </label>
        )}
      />
    </div>
  )
}

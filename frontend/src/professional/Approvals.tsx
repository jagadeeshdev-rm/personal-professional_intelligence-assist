import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError, api } from '../shared/api'
import { Button, Card, ErrorText } from '../shared/Card'
import type { ProMe } from './api'

type Req = {
  id: number; state: string; task: { id: number; title: string }; requested_by: { name: string }
  from_due_at: string | null; to_due_at: string; reason: string; revised_estimate_minutes: number; decision_comment: string
}
type Policy = { deadline_approval_threshold_hours: number | null; auto_schedule_on_assign: boolean }
const fmt = (s: string | null) => (s ? new Date(s).toLocaleString() : '—')

export function ProfessionalApprovals() {
  const qc = useQueryClient()
  const [error, setError] = useState('')
  const me = useQuery({ queryKey: ['professional', 'me'], queryFn: () => api<ProMe>('/professional/me/') })
  const perms = me.data?.permissions ?? []
  const canApprove = perms.includes('professional.approve')
  const canConfigure = perms.includes('org.configure')
  const pending = useQuery({ queryKey: ['professional', 'approvals'], enabled: canApprove, queryFn: () => api<Req[]>('/manager/approvals/') })
  const mine = useQuery({ queryKey: ['professional', 'my-requests'], queryFn: () => api<Req[]>('/professional/my-requests/') })
  const policy = useQuery({ queryKey: ['professional', 'policy'], enabled: canConfigure, queryFn: () => api<Policy>('/org/scheduling-policy/') })
  const refresh = () => qc.invalidateQueries({ queryKey: ['professional'] })
  const fail = (e: unknown) => setError(e instanceof ApiError ? String(e.body.code ?? e.message) : 'Request failed')

  const decide = (id: number, decision: string) => {
    const comment = decision === 'approve' ? (window.prompt('Comment (optional)') ?? '') : (window.prompt('Explain your decision (required)') ?? '')
    setError('')
    api(`/manager/approvals/${id}/decide/`, { method: 'POST', json: { decision, comment } }).then(refresh).catch(fail)
  }
  const savePolicy = (p: Partial<Policy>) => api('/org/scheduling-policy/', { method: 'PUT', json: p }).then(refresh).catch(fail)

  return (
    <div className="space-y-4">
      <ErrorText>{error}</ErrorText>
      {canApprove && (
        <Card title="Deadline changes awaiting your approval">
          {(pending.data ?? []).length === 0 ? <p className="text-sm text-slate-500">Nothing waiting.</p> : (
            <ul className="divide-y divide-slate-200">
              {pending.data!.map((r) => (
                <li key={r.id} className="py-3">
                  <div className="font-medium">{r.task.title} <span className="text-sm font-normal text-slate-500">— {r.requested_by.name}</span></div>
                  <div className="text-sm">{fmt(r.from_due_at)} → {fmt(r.to_due_at)} · new estimate {r.revised_estimate_minutes} min</div>
                  <div className="text-sm italic text-slate-600">“{r.reason}”</div>
                  <div className="mt-2 flex gap-2">
                    <Button className="bg-green-700 !px-3 !py-1 text-sm" onClick={() => decide(r.id, 'approve')}>Approve</Button>
                    <Button className="bg-amber-600 !px-3 !py-1 text-sm" onClick={() => decide(r.id, 'request_revision')}>Request revision</Button>
                    <Button className="bg-red-700 !px-3 !py-1 text-sm" onClick={() => decide(r.id, 'reject')}>Reject</Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
      <Card title="My deadline requests">
        {(mine.data ?? []).length === 0 ? <p className="text-sm text-slate-500">None.</p> : (
          <ul className="space-y-1 text-sm">
            {mine.data!.map((r) => <li key={r.id}>{r.task.title}: <b>{r.state.replace('_', ' ')}</b>{r.decision_comment && ` — ${r.decision_comment}`}</li>)}
          </ul>
        )}
      </Card>
      {canConfigure && policy.data && (
        <Card title="Scheduling policy (admin)">
          <label className="mb-2 block text-sm">Require approval when a deadline moves by more than (hours; blank = never)
            <input className="ml-2 w-24 rounded border border-slate-300 px-2 py-1" type="number" min={0}
              defaultValue={policy.data.deadline_approval_threshold_hours ?? ''}
              onBlur={(e) => savePolicy({ deadline_approval_threshold_hours: e.target.value === '' ? null : Number(e.target.value) })} />
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={policy.data.auto_schedule_on_assign} onChange={(e) => savePolicy({ auto_schedule_on_assign: e.target.checked })} />
            Automatically schedule tasks when assigned (inside the assignee&apos;s work availability)
          </label>
        </Card>
      )}
    </div>
  )
}

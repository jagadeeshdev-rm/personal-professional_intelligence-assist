import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError, api } from '../shared/api'
import { Button, Card, ErrorText } from '../shared/Card'
import { Badge, Banner } from '../shared/Tabs'
import type { TaskDetail, TaskSummary } from './api'

const key = ['professional', 'tasks']

export function MyTasks() {
  const [open, setOpen] = useState<number | null>(null)
  const { data = [] } = useQuery({ queryKey: key, queryFn: () => api<TaskSummary[]>('/professional/tasks/?mine=1') })
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Card title="My tasks">
        <ul className="space-y-2">
          {data.map((t) => (
            <li key={t.id}>
              <button className="w-full rounded border p-2 text-left hover:bg-slate-50" onClick={() => setOpen(t.id)}>
                {t.title} <Badge>{t.status}</Badge>
                <div className="text-xs text-slate-500">{t.project.name}{t.due_at ? ` · due ${new Date(t.due_at).toLocaleDateString()}` : ''}</div>
              </button>
            </li>
          ))}
          {data.length === 0 && <li className="text-sm text-slate-500">No tasks assigned.</li>}
        </ul>
      </Card>
      {open && <TaskPanel id={open} />}
    </div>
  )
}

export function TaskPanel({ id, canReview = false }: { id: number; canReview?: boolean }) {
  const qc = useQueryClient(); const [err, setErr] = useState('')
  const q = useQuery({ queryKey: ['professional', 'task', id], queryFn: () => api<TaskDetail>(`/professional/tasks/${id}/`) })
  const refresh = () => { qc.invalidateQueries({ queryKey: ['professional'] }); setErr('') }
  const fail = (e: unknown) => setErr(e instanceof ApiError ? String(e.body.reason ?? e.body.detail ?? JSON.stringify(e.body)) : 'Network error')
  const post = useMutation({ mutationFn: (a: { path: string; body: unknown }) => api(`/professional/tasks/${id}/${a.path}/`, { method: 'POST', json: a.body }), onSuccess: refresh, onError: fail })
  const review = useMutation({ mutationFn: (b: unknown) => api('/manager/reviews/', { method: 'POST', json: b }), onSuccess: refresh, onError: fail })
  const t = q.data
  if (!t) return <Card title="Task">Loading…</Card>

  const go = (to: string) => {
    const body: Record<string, unknown> = { to }
    if (to === 'blocked') body.reason = window.prompt('Why is this blocked?') ?? ''
    if (to === 'postponed') {
      body.reason = window.prompt('Reason for postponement?') ?? ''
      const d = window.prompt('New due date (YYYY-MM-DD)?')
      body.new_due_at = d ? new Date(d).toISOString() : null
      body.revised_estimate_minutes = Number(window.prompt('Revised estimate (minutes)?') ?? 0)
    }
    post.mutate({ path: 'transition', body })
  }
  const submit = () => {
    const notes = window.prompt('Completion notes?') ?? ''
    const ref = window.prompt('Evidence link / reference (optional)?') ?? ''
    post.mutate({ path: 'submit', body: { notes, evidence_type: ref ? 'link' : '', evidence_reference: ref } })
  }
  return (
    <Card title={t.title}>
      <ErrorText>{err}</ErrorText>
      <p className="mb-2 text-sm"><Badge>{t.status}</Badge> {t.project.name} · assignee {t.assignee?.name ?? '—'}</p>
      {t.acceptance_criteria && <p className="mb-2 text-sm"><b>Acceptance:</b> {t.acceptance_criteria}</p>}
      <p className="mb-2 text-sm">Due {t.due_at ? new Date(t.due_at).toLocaleString() : '—'}
        {t.original_due_at && t.due_at !== t.original_due_at && <span className="text-slate-500"> (originally {new Date(t.original_due_at).toLocaleDateString()})</span>}</p>
      {t.is_blocked_by_dependency && (
        <Banner tone="warn">Waiting on: {t.blocked_by.map((b) => `${b.title}${b.owner ? ` (${b.owner.name})` : ''}`).join(', ') || 'tasks you cannot view'}
          {t.hidden_blockers > 0 && t.blocked_by.length > 0 ? ` + ${t.hidden_blockers} not visible` : ''}</Banner>
      )}
      {t.blocked_reason && <Banner tone="warn">Blocked: {t.blocked_reason}</Banner>}
      <div className="mb-3 flex flex-wrap gap-2">
        {t.allowed_transitions.map((s) => <Button key={s} onClick={() => go(s)}>{s.replace('_', ' ')}</Button>)}
        {t.status === 'in_progress' && <Button className="bg-indigo-600" onClick={submit}>Submit for review</Button>}
        {['assigned', 'blocked', 'postponed'].includes(t.status) && <Button onClick={() => post.mutate({ path: 'schedule', body: {} })}>Auto-schedule</Button>}
        {canReview && t.status === 'submitted_for_review' && (<>
          <Button className="bg-emerald-600" onClick={() => review.mutate({ task_id: t.id, decision: 'approved', comments: window.prompt('Comments (optional)') ?? '' })}>Approve</Button>
          <Button className="bg-amber-600" onClick={() => review.mutate({ task_id: t.id, decision: 'changes_requested', comments: window.prompt('What needs to change?') ?? '' })}>Request changes</Button>
        </>)}
      </div>
      {t.reviews.length > 0 && <div className="mb-2 text-sm"><b>Feedback</b>{t.reviews.map((r) => <p key={r.id}>{r.decision.replace('_', ' ')}: {r.comments}</p>)}</div>}
      {t.submissions.length > 0 && <div className="mb-2 text-sm"><b>Submissions</b>{t.submissions.map((s) => <p key={s.id}>{s.notes} {s.evidence_reference}</p>)}</div>}
      {t.due_date_history.length > 0 && <div className="text-sm"><b>Date history</b>{t.due_date_history.map((h, i) => <p key={i}>{h.reason} → {new Date(h.to_due_at).toLocaleDateString()} ({h.revised_estimate_minutes} min){h.approved_by ? ' · approved' : ''}</p>)}</div>}
    </Card>
  )
}

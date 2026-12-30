import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../shared/api'
import { Card } from '../shared/Card'
import { Tabs } from '../shared/Tabs'
import type { ProMe } from './api'

type Group = { count: number; task_ids: number[] }
type Team = {
  scope: string
  totals: { by_status: Record<string, number>; overdue: Group }
  by_project: { project_id: number; name: string; by_status: Record<string, number>; overdue_count: number }[]
  members: { membership_id: number; name: string; open_count: number; open_effort_minutes: number; blocked: number; postponed: number; overdue: number }[]
  blockers: { task_id: number; title: string; reason: string; assignee: string | null }[]
  reviews: { awaiting_review: Group; changes_requested: Group; turnaround_hours: { sample_size: number; average: number | null } }
  workload: { members: { membership_id: number; name: string; effort_minutes: number; capacity_known: boolean; capacity_minutes: number | null; warning: string | null }[] }
  adherence: { completed_by_block_end: Group; completed_late: Group; not_completed: Group }
  explanation: { data_used: string[]; notes: string[] }
}
type Insights = {
  observed: { type: string; reason?: string; name?: string; count?: number; reasons?: string[]; title?: string; effort_minutes?: number; capacity_minutes?: number; source_task_ids: number[] }[]
  suggestions: { task_id: number; from_membership_id: number; to_membership_id: number; reason: string }[]
  interpretation: { text: string; model: string } | null
  disclaimer: string
}
type Weekly = { scope: string; completed_last_7_days: Group; blocked_now: Group; overdue_now: Group; due_next_7_days: Group }

const chips = (m: Record<string, number>) => Object.entries(m).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${v}`).join(' · ')
const ids = (g: Group) => (g.task_ids.length ? ` (tasks ${g.task_ids.join(', ')})` : '')

function TeamTab() {
  const q = useQuery({ queryKey: ['professional', 'report-team'], queryFn: () => api<Team>('/reports/team/') })
  const d = q.data
  if (q.isError) return <Card title="Team report">You do not have access to team reports.</Card>
  if (!d) return <p>Loading…</p>
  return (
    <div className="space-y-4">
      <Card title="Progress">
        <p className="text-sm">{chips(d.totals.by_status) || 'No tasks in your scope'}</p>
        <p className="text-sm text-slate-600">Overdue: {d.totals.overdue.count}{ids(d.totals.overdue)}</p>
        <ul className="mt-2 text-sm">{d.by_project.map((p) => <li key={p.project_id}><b>{p.name}</b>: {chips(p.by_status)}</li>)}</ul>
        <a className="mt-2 inline-block text-sm underline" href="/api/v1/reports/team/export/">Download CSV</a>
      </Card>
      <Card title="Blockers">
        {d.blockers.length === 0 ? <p className="text-sm text-slate-500">None.</p> : (
          <ul className="text-sm">{d.blockers.map((b) => <li key={b.task_id}>#{b.task_id} {b.title} ({b.assignee ?? 'unassigned'}): {b.reason || 'no reason recorded'}</li>)}</ul>
        )}
      </Card>
      <Card title="Workload (next 14 days)">
        <ul className="text-sm">
          {d.workload.members.map((m) => (
            <li key={m.membership_id} className={m.warning ? 'text-amber-800' : ''}>
              {m.name}: {m.effort_minutes} min assigned
              {m.capacity_known ? ` of ${m.capacity_minutes} min available${m.warning ? ' — over stated capacity' : ''}` : ' (capacity not stated)'}
            </li>
          ))}
        </ul>
      </Card>
      <Card title="Reviews & schedule adherence">
        <p className="text-sm">Awaiting review: {d.reviews.awaiting_review.count} · Changes requested: {d.reviews.changes_requested.count} · Turnaround: {d.reviews.turnaround_hours.average ?? 'n/a'} h (n={d.reviews.turnaround_hours.sample_size})</p>
        <p className="text-sm">Planned blocks — done by block end: {d.adherence.completed_by_block_end.count} · done late: {d.adherence.completed_late.count} · not done: {d.adherence.not_completed.count}</p>
      </Card>
      <Card title="About this data">
        <ul className="list-disc pl-5 text-xs text-slate-600">{d.explanation.data_used.map((x) => <li key={x}>{x}</li>)}{d.explanation.notes.map((x) => <li key={x}>{x}</li>)}</ul>
      </Card>
    </div>
  )
}

function InsightsTab() {
  const q = useQuery({ queryKey: ['professional', 'report-insights'], queryFn: () => api<Insights>('/reports/insights/') })
  const d = q.data
  if (q.isError) return <Card title="Insights">You do not have access to insights.</Card>
  if (!d) return <p>Loading…</p>
  return (
    <div className="space-y-4">
      <Card title="Observed facts">
        {d.observed.length === 0 ? <p className="text-sm text-slate-500">Nothing notable.</p> : (
          <ul className="space-y-1 text-sm">
            {d.observed.map((o, i) => (
              <li key={i}><b>{o.type.replace(/_/g, ' ')}</b>
                {o.reason && `: ${o.reason}`}{o.name && `: ${o.name} (${o.effort_minutes}/${o.capacity_minutes} min)`}{o.title && `: ${o.title}`}
                {o.reasons?.length ? ` — ${o.reasons.join('; ')}` : ''} <span className="text-xs text-slate-500">tasks {o.source_task_ids.join(', ')}</span></li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="Suggestions for your review">
        {d.suggestions.length === 0 ? <p className="text-sm text-slate-500">None.</p> : (
          <ul className="text-sm">{d.suggestions.map((s) => <li key={s.task_id}>Task #{s.task_id}: {s.reason} (not applied)</li>)}</ul>
        )}
      </Card>
      {d.interpretation && <Card title="AI interpretation"><p className="text-sm">{d.interpretation.text}</p><p className="text-xs text-slate-500">Generated by {d.interpretation.model} from the facts above.</p></Card>}
      <p className="text-xs text-slate-500">{d.disclaimer}</p>
    </div>
  )
}

function WeeklyTab() {
  const q = useQuery({ queryKey: ['professional', 'report-weekly'], queryFn: () => api<Weekly>('/reports/weekly/') })
  const d = q.data
  if (!d) return <p>Loading…</p>
  return (
    <Card title={`Weekly summary (${d.scope})`}>
      <ul className="text-sm">
        <li>Completed in the last 7 days: {d.completed_last_7_days.count}{ids(d.completed_last_7_days)}</li>
        <li>Blocked now: {d.blocked_now.count}{ids(d.blocked_now)}</li>
        <li>Overdue now: {d.overdue_now.count}{ids(d.overdue_now)}</li>
        <li>Due in the next 7 days: {d.due_next_7_days.count}{ids(d.due_next_7_days)}</li>
      </ul>
    </Card>
  )
}

export function ProfessionalReports() {
  const me = useQuery({ queryKey: ['professional', 'me'], queryFn: () => api<ProMe>('/professional/me/') })
  const manager = me.data?.permissions.includes('professional.view_reports') ?? false
  const tabs = manager ? ['Team', 'Insights', 'Weekly'] : ['Weekly']
  const [tab, setTab] = useState(manager ? 'Team' : 'Weekly')
  return (
    <div>
      <Tabs tabs={tabs} value={manager ? tab : 'Weekly'} onChange={setTab} />
      {manager && tab === 'Team' && <TeamTab />}
      {manager && tab === 'Insights' && <InsightsTab />}
      {(!manager || tab === 'Weekly') && <WeeklyTab />}
    </div>
  )
}

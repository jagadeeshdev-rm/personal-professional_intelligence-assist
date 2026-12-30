import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { useState } from 'react'
import { useAuth } from '../app/auth'
import { api } from '../shared/api'
import { useDialogs } from '../shared/Dialogs'
import { ScheduleView } from './ScheduleView'

type Breakdown = { complete: number; partial: number; pending: number; postponed: number; skipped: number }
type Overview = {
  today: { date: string; timezone: string; completion: { done: number; total: number }; breakdown: Breakdown }
  week: { breakdown: Breakdown }
  all: { breakdown: Breakdown }
  days: { date: string; label: string; done: number; total: number }[]
  streak: number
  today_tasks: { id: number; title: string; status: string; priority: number; due_at: string | null }[]
  today_routines: { id: number; title: string; start_time: string | null; status: string }[]
  counts: { tasks: number; routines: number }
  level: {
    xp: number; level: number; level_start: number; next_level_at: number
    achievements: { id: string; title: string; desc: string; icon: string; progress: number; target: number; earned: boolean }[]
  }
}

const SLICES: { key: keyof Breakdown; label: string; color: string }[] = [
  { key: 'complete', label: 'Completed', color: '#10b981' },
  { key: 'partial', label: 'Partly done', color: '#f59e0b' },
  { key: 'pending', label: 'Not done yet', color: '#94a3b8' },
  { key: 'postponed', label: 'Postponed', color: '#6366f1' },
  { key: 'skipped', label: 'Skipped', color: '#f43f5e' },
]
const RANGES = [{ k: 'today', label: 'Today' }, { k: 'week', label: '7 days' }, { k: 'all', label: 'All time' }] as const

function Donut({ b }: { b: Breakdown }) {
  const total = SLICES.reduce((n, s) => n + b[s.key], 0)
  const R = 54; const C = 2 * Math.PI * R
  const arcs = SLICES.map((s) => ({ ...s, len: total ? (b[s.key] / total) * C : 0 }))
    .map((a, i, all) => ({ ...a, start: all.slice(0, i).reduce((n, x) => n + x.len, 0) }))
  const pct = total ? Math.round((b.complete / total) * 100) : 0
  return (
    <svg viewBox="0 0 140 140" role="img" aria-label={`${pct}% of tasks completed`} className="mx-auto h-48 w-48">
      <circle cx="70" cy="70" r={R} fill="none" stroke="#e2e8f0" strokeWidth="16" />
      {arcs.filter((a) => a.len > 0).map((a) => (
        <circle key={a.key} cx="70" cy="70" r={R} fill="none" stroke={a.color} strokeWidth="16"
          strokeDasharray={`${a.len} ${C - a.len}`} strokeDashoffset={-a.start} transform="rotate(-90 70 70)" />
      ))}
      <text x="70" y="68" textAnchor="middle" className="fill-slate-900 text-[26px] font-semibold">{pct}%</text>
      <text x="70" y="86" textAnchor="middle" className="fill-slate-500 text-[9px]">completed</text>
    </svg>
  )
}

function Ring({ pct }: { pct: number }) {
  const R = 38; const C = 2 * Math.PI * R
  return (
    <svg viewBox="0 0 96 96" className="h-28 w-28 shrink-0" role="img" aria-label={`${pct}% of today's tasks done`}>
      <circle cx="48" cy="48" r={R} fill="none" stroke="rgba(255,255,255,.2)" strokeWidth="9" />
      <circle cx="48" cy="48" r={R} fill="none" stroke="#5eead4" strokeWidth="9" strokeLinecap="round"
        strokeDasharray={`${(pct / 100) * C} ${C}`} transform="rotate(-90 48 48)" style={{ transition: 'stroke-dasharray .8s ease' }} />
      <text x="48" y="53" textAnchor="middle" className="fill-white text-[20px] font-semibold">{pct}%</text>
    </svg>
  )
}

function Stat({ label, value, hint, grad, to }: { label: string; value: string | number; hint?: string; grad: string; to?: string }) {
  const body = (
    <div className={`relative overflow-hidden rounded-2xl p-4 text-white shadow-md transition hover:-translate-y-0.5 hover:shadow-lg ${grad}`}>
      <div className="absolute -right-5 -top-5 h-20 w-20 rounded-full bg-white/15" />
      <p className="text-xs font-medium uppercase tracking-wide text-white/80">{label}</p>
      <p className="mt-1 text-3xl font-bold">{value}</p>
      {hint && <p className="text-xs text-white/80">{hint}</p>}
    </div>
  )
  return to ? <Link to={to}>{body}</Link> : body
}

function WeekBars({ days }: { days: Overview['days'] }) {
  const max = Math.max(1, ...days.map((d) => d.total))
  return (
    <div className="flex h-36 items-end gap-2" role="img" aria-label="Tasks completed per day, last 7 days">
      {days.map((d) => (
        <div key={d.date} className="flex flex-1 flex-col items-center gap-1">
          <div className="flex h-28 w-full items-end justify-center rounded-lg bg-slate-100">
            <div className="relative flex w-full flex-col justify-end overflow-hidden rounded-lg" style={{ height: `${(d.total / max) * 100}%` }} title={`${d.done} of ${d.total} done`}>
              <div className="bg-slate-300" style={{ height: `${d.total ? ((d.total - d.done) / d.total) * 100 : 0}%` }} />
              <div className="bg-gradient-to-t from-emerald-500 to-teal-400" style={{ height: `${d.total ? (d.done / d.total) * 100 : 0}%` }} />
            </div>
          </div>
          <span className="text-[11px] text-slate-500">{d.label}</span>
        </div>
      ))}
    </div>
  )
}

export function Dashboard() {
  const { me } = useAuth()
  const [hour] = useState(() => new Date().getHours())
  const [range, setRange] = useState<(typeof RANGES)[number]['k']>('today')
  const { data, error } = useQuery({ queryKey: ['personal', 'overview'], queryFn: () => api<Overview>('/personal/overview/') })
  const qc = useQueryClient(); const { toast } = useDialogs()
  const refresh = () => qc.invalidateQueries({ queryKey: ['personal'] })
  const doneTask = useMutation({ mutationFn: (id: number) => api(`/personal/tasks/${id}/status/`, { method: 'POST', json: { status: 'complete' } }), onSuccess: refresh })
  const doneRoutine = useMutation({
    mutationFn: (id: number) => api(`/personal/routines/${id}/occurrence/`, { method: 'POST', json: { date: data?.today.date, status: 'complete' } }), onSuccess: refresh,
  })
  const plan = useMutation({
    mutationFn: () => api<{ planned: { title: string }[]; unplaced: unknown[] }>('/personal/plan-day/', { method: 'POST', json: {} }),
    onSuccess: (r) => {
      refresh()
      if (!r.planned.length && !r.unplaced.length) toast('Nothing to plan', 'Everything open is already on your calendar.')
      else toast(`Planned ${r.planned.length} task${r.planned.length === 1 ? '' : 's'}`, r.unplaced.length ? `${r.unplaced.length} did not fit in free time.` : 'Placed in free time on your calendar.', 'success')
    },
  })
  const lv = data?.level
  const lvPct = lv ? Math.round(((lv.xp - lv.level_start) / (lv.next_level_at - lv.level_start)) * 100) : 0
  if (error) return <p className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">Cannot load your dashboard. Sign out and in again.</p>
  const b = data?.[range].breakdown
  const total = b ? SLICES.reduce((n, s) => n + b[s.key], 0) : 0
  const first = (me?.full_name || '').split(' ')[0]
  const greet = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening'
  const c = data?.today.completion
  const pct = c && c.total ? Math.round((c.done / c.total) * 100) : 0
  const focus = (data?.today_tasks.length ?? 0) + (data?.today_routines.filter((r) => r.status !== 'complete').length ?? 0)
  return (
    <div className="space-y-6">
      <header className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-indigo-700 via-violet-700 to-teal-600 p-6 text-white shadow-xl sm:p-8">
        <div className="absolute -right-10 -top-16 h-56 w-56 rounded-full bg-white/10" />
        <div className="absolute -bottom-20 right-24 h-48 w-48 rounded-full bg-teal-300/20" />
        <div className="relative flex flex-wrap items-center justify-between gap-6">
          <div className="min-w-0">
            <p className="text-sm text-white/70">{data ? `${data.today.date} · ${data.today.timezone}` : 'Loading…'}</p>
            <h1 className="text-3xl font-bold tracking-tight">{greet}{first ? `, ${first}` : ''}</h1>
            {lv && (
              <div className="mt-2 max-w-xs" title={`${lv.xp} XP · next level at ${lv.next_level_at}`}>
                <div className="h-2 overflow-hidden rounded-full bg-white/20"><div className="h-full rounded-full bg-gradient-to-r from-amber-300 to-teal-300 transition-all duration-700" style={{ width: `${lvPct}%` }} /></div>
                <p className="mt-1 text-xs text-white/70">{lv.xp} XP · {lv.next_level_at - lv.xp} to level {lv.level + 1}</p>
              </div>
            )}
            <p className="mt-1 text-white/80">
              {!data ? '' : focus === 0 ? 'All clear. Nothing waiting for you today.' : `${focus} thing${focus === 1 ? '' : 's'} on your plate today.`}
            </p>
            <div className="mt-4 flex flex-wrap gap-2 text-sm">
              <span className="rounded-full bg-white/15 px-3 py-1">🔥 {data?.streak ?? 0}-day streak</span>
              <span className="rounded-full bg-amber-300 px-3 py-1 font-semibold text-amber-950">⭐ Level {lv?.level ?? 1}</span>
              <button onClick={() => plan.mutate()} disabled={plan.isPending} className="rounded-full bg-teal-300 px-3 py-1 font-semibold text-teal-950 hover:bg-teal-200 disabled:opacity-60">✨ {plan.isPending ? 'Planning…' : 'Plan my day'}</button>
              <Link to="/personal/tasks" className="rounded-full bg-white px-3 py-1 font-medium text-indigo-700 hover:bg-teal-50">+ New task</Link>
              <Link to="/personal/routines" className="rounded-full bg-white/15 px-3 py-1 hover:bg-white/25">+ New routine</Link>
            </div>
          </div>
          <Ring pct={pct} />
        </div>
      </header>

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Tasks" value={data?.counts.tasks ?? '–'} hint="all time" grad="bg-gradient-to-br from-indigo-500 to-indigo-700" to="/personal/tasks" />
        <Stat label="Routines" value={data?.counts.routines ?? '–'} hint="active habits of the week" grad="bg-gradient-to-br from-teal-500 to-emerald-600" to="/personal/routines" />
        <Stat label="Done today" value={c ? `${c.done}/${c.total}` : '–'} hint="tasks" grad="bg-gradient-to-br from-fuchsia-500 to-pink-600" />
        <Stat label="Postponed (7d)" value={data?.week.breakdown.postponed ?? '–'} hint="carried forward" grad="bg-gradient-to-br from-amber-500 to-orange-600" />
      </div>

      <div className="grid gap-6 xl:grid-cols-3">
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm xl:col-span-2">
          <h2 className="mb-3 font-semibold text-slate-800">Today's focus</h2>
          <ul className="grid gap-2 sm:grid-cols-2">
            {data?.today_routines.map((r) => (
              <li key={`r${r.id}`} className="flex items-center gap-3 rounded-xl bg-teal-50 p-3">
                <button aria-label={`Mark ${r.title} done`} disabled={r.status === 'complete'} onClick={() => doneRoutine.mutate(r.id)}
                  className={`h-6 w-6 shrink-0 rounded-full border-2 ${r.status === 'complete' ? 'border-teal-600 bg-teal-600 text-white' : 'border-teal-400 hover:bg-teal-100'}`}>{r.status === 'complete' ? '✓' : ''}</button>
                <span className={`min-w-0 flex-1 truncate text-sm ${r.status === 'complete' ? 'text-slate-400 line-through' : 'text-slate-800'}`}>{r.title}</span>
                <span className="rounded-full bg-white px-2 py-0.5 text-[11px] text-teal-700">routine{r.start_time ? ` · ${r.start_time}` : ''}</span>
              </li>
            ))}
            {data?.today_tasks.map((t) => (
              <li key={`t${t.id}`} className="flex items-center gap-3 rounded-xl bg-indigo-50 p-3">
                <button aria-label={`Mark ${t.title} done`} onClick={() => doneTask.mutate(t.id)} className="h-6 w-6 shrink-0 rounded-full border-2 border-indigo-400 hover:bg-indigo-100" />
                <span className="min-w-0 flex-1 truncate text-sm text-slate-800">{t.title}</span>
                <span className="rounded-full bg-white px-2 py-0.5 text-[11px] text-indigo-700">P{t.priority}</span>
              </li>
            ))}
          </ul>
          {data && focus === 0 && !data.today_routines.length && <p className="text-sm text-slate-500">Nothing due. Ask the Falcon assistant to add something.</p>}
        </section>
        <aside className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="mb-3 font-semibold text-slate-800">Last 7 days</h2>
          {data && <WeekBars days={data.days} />}
          <p className="mt-2 flex items-center gap-3 text-xs text-slate-500"><span className="h-2 w-2 rounded-full bg-emerald-500" />done<span className="h-2 w-2 rounded-full bg-slate-300" />not yet</p>
        </aside>
      </div>

      {lv && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="mb-3 font-semibold text-slate-800">Achievements <span className="text-sm font-normal text-slate-400">· {lv.achievements.filter((a) => a.earned).length}/{lv.achievements.length}</span></h2>
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {lv.achievements.map((a) => (
              <li key={a.id} className={`rounded-xl border p-3 ${a.earned ? 'border-amber-300 bg-gradient-to-br from-amber-50 to-orange-50' : 'border-slate-200 bg-slate-50'}`}>
                <div className="flex items-center gap-2">
                  <span className={`text-2xl ${a.earned ? '' : 'opacity-30 grayscale'}`} aria-hidden>{a.icon}</span>
                  <div className="min-w-0"><p className={`truncate text-sm font-semibold ${a.earned ? 'text-amber-900' : 'text-slate-500'}`}>{a.title}</p><p className="truncate text-xs text-slate-500">{a.desc}</p></div>
                </div>
                {!a.earned && <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-200"><div className="h-full rounded-full bg-indigo-400" style={{ width: `${(a.progress / a.target) * 100}%` }} /></div>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="grid gap-6 xl:grid-cols-3">
        <aside className="h-fit rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="font-semibold text-slate-800">Work completed</h2>
            <div className="flex rounded-lg bg-slate-100 p-0.5 text-xs">
              {RANGES.map((r) => (
                <button key={r.k} onClick={() => setRange(r.k)}
                  className={`rounded-md px-2.5 py-1 ${range === r.k ? 'bg-white font-medium text-slate-900 shadow-sm' : 'text-slate-500'}`}>{r.label}</button>
              ))}
            </div>
          </div>
          {b && <Donut b={b} />}
          {b && total === 0 && <p className="mt-2 text-center text-sm text-slate-500">No tasks in this range yet.</p>}
          <ul className="mt-5 space-y-2 text-sm">
            {SLICES.map((s) => (
              <li key={s.key} className="flex items-center gap-2">
                <span className="h-3 w-3 rounded-full" style={{ background: s.color }} />
                <span className="flex-1 text-slate-600">{s.label}</span>
                <span className="font-medium text-slate-900">{b?.[s.key] ?? 0}</span>
              </li>
            ))}
          </ul>
        </aside>
        <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm xl:col-span-2">
          <h2 className="mb-3 font-semibold text-slate-800">Your calendar</h2>
          <ScheduleView />
        </section>
      </div>
    </div>
  )
}

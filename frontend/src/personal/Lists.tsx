import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { api } from '../shared/api'
import { Button, Card, Field } from '../shared/Card'
import { useDialogs } from '../shared/Dialogs'
import { Badge } from '../shared/Tabs'
import { P, type Goal, type Habit, type Reminder, type Routine, type Task } from './api'

function useList<T>(kind: string) {
  return useQuery({ queryKey: ['personal', kind], queryFn: () => P.list<T>(kind) })
}
function useInvalidate() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: ['personal'] })
}

const inputCls = 'w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200'
const toLocalInput = (iso: string | null) => {
  if (!iso) return ''
  const d = new Date(iso); const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}

function TaskEditor({ t, onDone }: { t: Task; onDone: () => void }) {
  const inv = useInvalidate()
  const [f, setF] = useState({ title: t.title, notes: t.notes ?? '', est: t.estimate_minutes ?? '', priority: t.priority, due: toLocalInput(t.due_at) })
  const save = useMutation({
    mutationFn: () => P.patch('tasks', t.id, {
      title: f.title, notes: f.notes, priority: f.priority,
      estimate_minutes: f.est === '' ? null : Number(f.est),
      due_at: f.due ? new Date(f.due).toISOString() : null,
    }),
    onSuccess: () => { inv(); onDone() },
  })
  return (
    <form className="grid w-full gap-2 sm:grid-cols-2" onSubmit={(e: FormEvent) => { e.preventDefault(); if (f.title.trim()) save.mutate() }}>
      <label className="text-sm sm:col-span-2"><span className="mb-1 block font-medium">Title</span>
        <input aria-label="Edit title" className={inputCls} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} required /></label>
      <label className="text-sm sm:col-span-2"><span className="mb-1 block font-medium">Notes</span>
        <textarea className={inputCls} rows={2} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></label>
      <label className="text-sm"><span className="mb-1 block font-medium">Due</span>
        <input type="datetime-local" className={inputCls} value={f.due} onChange={(e) => setF({ ...f, due: e.target.value })} /></label>
      <label className="text-sm"><span className="mb-1 block font-medium">Estimate (minutes)</span>
        <input type="number" min={5} className={inputCls} value={f.est} onChange={(e) => setF({ ...f, est: e.target.value === '' ? '' : Number(e.target.value) })} /></label>
      <label className="text-sm"><span className="mb-1 block font-medium">Priority</span>
        <select className={inputCls} value={f.priority} onChange={(e) => setF({ ...f, priority: Number(e.target.value) })}>
          {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}{n === 1 ? ' (highest)' : n === 5 ? ' (lowest)' : ''}</option>)}
        </select></label>
      <div className="flex items-end gap-2">
        <Button type="submit" className="bg-indigo-600">Save</Button>
        <Button type="button" className="bg-slate-500" onClick={onDone}>Cancel</Button>
      </div>
    </form>
  )
}

type Page<T> = { count: number; page: number; pages: number; page_size: number; results: T[] }
function usePaged<T>(kind: string, params: Record<string, string>, page: number) {
  const qs = new URLSearchParams({ ...Object.fromEntries(Object.entries(params).filter(([, v]) => v)), page: String(page), page_size: '8' })
  return useQuery({
    queryKey: ['personal', kind, 'paged', qs.toString()], placeholderData: (prev) => prev,
    queryFn: () => api<Page<T>>(`/personal/${kind}/?${qs}`),
  })
}

function Pager({ page, pages, count, onPage }: { page: number; pages: number; count: number; onPage: (n: number) => void }) {
  if (count === 0) return null
  const nums = Array.from({ length: pages }, (_, i) => i + 1).filter((n) => n === 1 || n === pages || Math.abs(n - page) <= 1)
  return (
    <nav aria-label="Pagination" className="mt-4 flex flex-wrap items-center justify-between gap-2 text-sm">
      <span className="text-slate-500">{count} total · page {page} of {pages}</span>
      <div className="flex items-center gap-1">
        <button disabled={page <= 1} onClick={() => onPage(page - 1)} className="rounded-lg border border-slate-300 px-3 py-1.5 hover:bg-slate-100 disabled:opacity-40">Prev</button>
        {nums.map((n, i) => (
          <span key={n} className="flex items-center gap-1">
            {i > 0 && n - nums[i - 1] > 1 && <span className="text-slate-400">…</span>}
            <button onClick={() => onPage(n)} aria-current={n === page ? 'page' : undefined}
              className={`h-8 min-w-8 rounded-lg px-2 ${n === page ? 'bg-indigo-600 font-medium text-white' : 'border border-slate-300 hover:bg-slate-100'}`}>{n}</button>
          </span>
        ))}
        <button disabled={page >= pages} onClick={() => onPage(page + 1)} className="rounded-lg border border-slate-300 px-3 py-1.5 hover:bg-slate-100 disabled:opacity-40">Next</button>
      </div>
    </nav>
  )
}

const STATUS_TONE: Record<string, string> = {
  complete: 'border-l-emerald-500', partial: 'border-l-amber-500', todo: 'border-l-slate-300', postponed: 'border-l-indigo-500', skipped: 'border-l-rose-400',
}

export function Tasks() {
  const inv = useInvalidate(); const { confirm, prompt } = useDialogs(); const [title, setTitle] = useState('')
  const [editing, setEditing] = useState<number | null>(null)
  const [f, setF] = useState({ q: '', status: '', priority: '', sort: 'newest' }); const [page, setPage] = useState(1)
  const { data } = usePaged<Task>('tasks', f, page)
  const upd = (patch: Partial<typeof f>) => { setF({ ...f, ...patch }); setPage(1) }
  const add = useMutation({ mutationFn: () => P.create('tasks', { title }), onSuccess: () => { setTitle(''); inv() } })
  const set = useMutation({ mutationFn: (a: { id: number; body: unknown }) => P.taskStatus(a.id, a.body), onSuccess: inv })
  const del = useMutation({ mutationFn: (id: number) => P.remove('tasks', id), onSuccess: inv })
  const remove = async (t: Task) => { if (await confirm({ title: 'Delete this task?', message: `"${t.title}" will be removed. This cannot be undone.`, confirmLabel: 'Delete', danger: true })) del.mutate(t.id) }
  const postpone = async (t: Task) => {
    const to = await prompt({ title: 'Carry forward to which date?', type: 'date', confirmLabel: 'Postpone' })
    if (to) set.mutate({ id: t.id, body: { status: 'postponed', to_date: to } })
  }
  const partial = async (t: Task) => {
    const p = Number(await prompt({ title: 'How much is done? (1-99 %)', type: 'number', placeholder: '50', confirmLabel: 'Save' }))
    if (p >= 1 && p <= 99) set.mutate({ id: t.id, body: { status: 'partial', percent: p } })
  }
  const rows = data?.results ?? []
  return (
    <Card title="Tasks">
      <form className="mb-3 flex gap-2" onSubmit={(e: FormEvent) => { e.preventDefault(); if (title) add.mutate() }}>
        <input aria-label="New task" className="flex-1 rounded-lg border border-slate-300 px-3 py-2" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Add a task" />
        <Button type="submit">Add</Button>
      </form>
      <div className="mb-4 grid gap-2 sm:grid-cols-4">
        <input aria-label="Search tasks" className={inputCls} placeholder="Search…" value={f.q} onChange={(e) => upd({ q: e.target.value })} />
        <select aria-label="Filter by status" className={inputCls} value={f.status} onChange={(e) => upd({ status: e.target.value })}>
          <option value="">All statuses</option><option value="todo">Not done</option><option value="partial">Partly done</option><option value="complete">Completed</option><option value="postponed">Postponed</option><option value="skipped">Skipped</option>
        </select>
        <select aria-label="Filter by priority" className={inputCls} value={f.priority} onChange={(e) => upd({ priority: e.target.value })}>
          <option value="">Any priority</option>{[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>Priority {n}</option>)}
        </select>
        <select aria-label="Sort" className={inputCls} value={f.sort} onChange={(e) => upd({ sort: e.target.value })}>
          <option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="due">Due soonest</option><option value="priority">Highest priority</option><option value="title">A–Z</option>
        </select>
      </div>
      <ul className="space-y-2">
        {rows.map((t) => (
          <li key={t.id} className={`flex flex-wrap items-center gap-2 rounded-xl border border-l-4 bg-white p-3 ${STATUS_TONE[t.status] ?? ''}`}>
            {editing === t.id ? <TaskEditor t={t} onDone={() => setEditing(null)} /> : (<>
              <span className="min-w-0 flex-1 break-words">{t.title} <Badge>{t.status}</Badge>
                {t.current_date !== t.planned_date && <span className="ml-2 text-xs text-slate-500">planned {t.planned_date} → now {t.current_date}</span>}
              </span>
              <div className="flex flex-wrap gap-1.5">
                <Button className="!px-3 !py-1.5 text-sm" onClick={() => set.mutate({ id: t.id, body: { status: 'complete' } })}>Done</Button>
                <Button className="!px-3 !py-1.5 text-sm" onClick={() => void partial(t)}>Partial</Button>
                <Button className="!px-3 !py-1.5 text-sm" onClick={() => void postpone(t)}>Postpone</Button>
                <Button className="!px-3 !py-1.5 text-sm" onClick={() => set.mutate({ id: t.id, body: { status: 'skipped' } })}>Skip</Button>
                <Button className="bg-indigo-600 !px-3 !py-1.5 text-sm" aria-label={`Edit ${t.title}`} onClick={() => setEditing(t.id)}>Edit</Button>
                <Button className="bg-rose-600 !px-3 !py-1.5 text-sm" aria-label={`Delete ${t.title}`} onClick={() => void remove(t)}>Delete</Button>
              </div>
            </>)}
          </li>
        ))}
        {rows.length === 0 && <li className="text-sm text-slate-500">{data ? 'No tasks match.' : 'Loading…'}</li>}
      </ul>
      {data && <Pager page={data.page} pages={data.pages} count={data.count} onPage={setPage} />}
    </Card>
  )
}

type Day = { routines: { routine_id: number; status: string }[] }

function RoutineEditor({ r, onDone }: { r: Routine; onDone: () => void }) {
  const inv = useInvalidate()
  const [f, setF] = useState({ title: r.title, freq: r.recurrence_rule.freq, start_time: (r.start_time ?? '').slice(0, 5), duration: r.duration_minutes })
  const save = useMutation({
    mutationFn: () => P.patch('routines', r.id, {
      title: f.title, recurrence_rule: { ...r.recurrence_rule, freq: f.freq },
      start_time: f.start_time || null, duration_minutes: f.duration,
    }),
    onSuccess: () => { inv(); onDone() },
  })
  return (
    <form className="grid w-full gap-2 sm:grid-cols-4" onSubmit={(e) => { e.preventDefault(); if (f.title.trim()) save.mutate() }}>
      <label className="text-sm"><span className="mb-1 block font-medium">Title</span>
        <input aria-label="Edit title" className={inputCls} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} required /></label>
      <label className="text-sm"><span className="mb-1 block font-medium">Repeats</span>
        <select className={inputCls} value={f.freq} onChange={(e) => setF({ ...f, freq: e.target.value })}>
          <option value="daily">Daily</option><option value="weekdays">Weekdays</option><option value="weekly">Weekly</option><option value="once">Once</option>
        </select></label>
      <label className="text-sm"><span className="mb-1 block font-medium">Start</span>
        <input type="time" className={inputCls} value={f.start_time} onChange={(e) => setF({ ...f, start_time: e.target.value })} /></label>
      <label className="text-sm"><span className="mb-1 block font-medium">Minutes</span>
        <input type="number" min={5} className={inputCls} value={f.duration} onChange={(e) => setF({ ...f, duration: Number(e.target.value) })} /></label>
      <div className="flex gap-2 sm:col-span-4">
        <Button type="submit" className="bg-indigo-600">Save</Button>
        <Button type="button" className="bg-slate-500" onClick={onDone}>Cancel</Button>
      </div>
    </form>
  )
}

export function Routines() {
  const inv = useInvalidate(); const { confirm } = useDialogs()
  const [flt, setFlt] = useState({ q: '', freq: '' }); const [page, setPage] = useState(1)
  const paged = usePaged<Routine>('routines', flt, page); const data = paged.data?.results ?? []
  const updR = (patch: Partial<typeof flt>) => { setFlt({ ...flt, ...patch }); setPage(1) }
  const [editing, setEditing] = useState<number | null>(null)
  const [f, setF] = useState({ title: '', freq: 'daily', start_time: '07:00', duration: 30 })
  const overview = useQuery({ queryKey: ['personal', 'overview'], queryFn: () => api<{ today: { date: string } }>('/personal/overview/') })
  const today = overview.data?.today.date
  const day = useQuery({
    queryKey: ['personal', 'routine-day', today], enabled: !!today,
    queryFn: () => P.schedule('day', today!) as unknown as Promise<Day>,
  })
  const statusOf = (id: number) => day.data?.routines.find((x) => x.routine_id === id)?.status
  const isDue = (id: number) => day.data?.routines.some((x) => x.routine_id === id) ?? false
  const mark = useMutation({
    mutationFn: (a: { id: number; status: 'complete' | 'todo' }) => api(`/personal/routines/${a.id}/occurrence/`, { method: 'POST', json: { date: today, status: a.status } }),
    onSuccess: inv,
  })
  const add = useMutation({
    mutationFn: () => P.create('routines', {
      title: f.title, recurrence_rule: { freq: f.freq }, start_date: today ?? new Date().toISOString().slice(0, 10),
      start_time: f.start_time, duration_minutes: f.duration,
    }),
    onSuccess: () => { setF({ ...f, title: '' }); inv() },
  })
  const del = useMutation({ mutationFn: (id: number) => P.remove('routines', id), onSuccess: inv })
  const remove = async (r: Routine) => { if (await confirm({ title: 'Delete this routine?', message: `"${r.title}" and its history will be removed. This cannot be undone.`, confirmLabel: 'Delete', danger: true })) del.mutate(r.id) }
  return (
    <Card title="Routines">
      <form className="mb-3 grid gap-2 sm:grid-cols-4" onSubmit={(e) => { e.preventDefault(); if (f.title) add.mutate() }}>
        <Field label="Title" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
        <label className="text-sm"><span className="mb-1 block font-medium">Repeats</span>
          <select className="w-full rounded border px-3 py-2" value={f.freq} onChange={(e) => setF({ ...f, freq: e.target.value })}>
            <option value="daily">Daily</option><option value="weekdays">Weekdays</option><option value="weekly">Weekly</option><option value="once">Once</option>
          </select></label>
        <Field label="Start" type="time" value={f.start_time} onChange={(e) => setF({ ...f, start_time: e.target.value })} />
        <Field label="Minutes" type="number" min={5} value={f.duration} onChange={(e) => setF({ ...f, duration: Number(e.target.value) })} />
        <Button type="submit">Add routine</Button>
      </form>
      <div className="mb-4 grid gap-2 sm:grid-cols-2">
        <input aria-label="Search routines" className={inputCls} placeholder="Search…" value={flt.q} onChange={(e) => updR({ q: e.target.value })} />
        <select aria-label="Filter by repeat" className={inputCls} value={flt.freq} onChange={(e) => updR({ freq: e.target.value })}>
          <option value="">Any repeat</option><option value="daily">Daily</option><option value="weekdays">Weekdays</option><option value="weekly">Weekly</option><option value="once">Once</option>
        </select>
      </div>
      <ul className="space-y-2 text-sm">
        {data.map((r) => {
          const st = statusOf(r.id); const done = st === 'complete'
          return (
            <li key={r.id} className="flex flex-wrap items-center gap-2 rounded-xl border border-l-4 border-l-teal-500 bg-white p-3">
              {editing === r.id ? <RoutineEditor r={r} onDone={() => setEditing(null)} /> : (<>
                <span className={`flex-1 ${done ? 'text-slate-400 line-through' : ''}`}>{r.title} — {r.recurrence_rule.freq} {r.start_time?.slice(0, 5)} ({r.duration_minutes} min)
                  {done && <span className="ml-2 no-underline"><Badge>done today</Badge></span>}
                </span>
                {isDue(r.id) && (done
                  ? <Button className="bg-slate-500" onClick={() => mark.mutate({ id: r.id, status: 'todo' })}>Undo</Button>
                  : <Button className="bg-emerald-600" onClick={() => mark.mutate({ id: r.id, status: 'complete' })}>Done today</Button>)}
                {!isDue(r.id) && <span className="text-xs text-slate-500">not scheduled today</span>}
                <Button className="bg-indigo-600" aria-label={`Edit ${r.title}`} onClick={() => setEditing(r.id)}>Edit</Button>
                <Button className="bg-rose-600" aria-label={`Delete ${r.title}`} onClick={() => void remove(r)}>Delete</Button>
              </>)}
            </li>
          )
        })}
        {data.length === 0 && <li className="text-slate-500">{paged.data ? 'No routines match.' : 'Loading…'}</li>}
      </ul>
      {paged.data && <Pager page={paged.data.page} pages={paged.data.pages} count={paged.data.count} onPage={setPage} />}
    </Card>
  )
}

export function GoalsHabits() {
  const goals = useList<Goal>('goals'); const habits = useList<Habit>('habits'); const inv = useInvalidate()
  const [g, setG] = useState(''); const [h, setH] = useState('')
  const addG = useMutation({ mutationFn: () => P.create('goals', { title: g }), onSuccess: () => { setG(''); inv() } })
  const addH = useMutation({ mutationFn: () => P.create('habits', { title: h, recurrence_rule: { freq: 'daily' } }), onSuccess: () => { setH(''); inv() } })
  const done = useMutation({
    mutationFn: (id: number) => P.create(`habits/${id}/complete`, { date: new Date().toISOString().slice(0, 10) }), onSuccess: inv,
  })
  const progress = useMutation({ mutationFn: (a: { id: number; v: number }) => P.patch('goals', a.id, { progress_percent: a.v }), onSuccess: inv })
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Card title="Goals">
        <form className="mb-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (g) addG.mutate() }}>
          <input aria-label="New goal" className="flex-1 rounded border px-3 py-2" value={g} onChange={(e) => setG(e.target.value)} /><Button type="submit">Add</Button>
        </form>
        {(goals.data ?? []).map((x) => (
          <div key={x.id} className="mb-2 text-sm">{x.title} — {x.progress_percent}%
            <input aria-label={`Progress for ${x.title}`} type="range" min={0} max={100} value={x.progress_percent} className="w-full"
              onChange={(e) => progress.mutate({ id: x.id, v: Number(e.target.value) })} /></div>
        ))}
      </Card>
      <Card title="Habits">
        <form className="mb-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (h) addH.mutate() }}>
          <input aria-label="New habit" className="flex-1 rounded border px-3 py-2" value={h} onChange={(e) => setH(e.target.value)} /><Button type="submit">Add</Button>
        </form>
        {(habits.data ?? []).map((x) => (
          <div key={x.id} className="mb-1 flex items-center gap-2 text-sm"><span className="flex-1">{x.title} — streak {x.current_streak}</span>
            <Button onClick={() => done.mutate(x.id)}>Done today</Button></div>
        ))}
      </Card>
    </div>
  )
}

export function Reminders() {
  const inv = useInvalidate(); const { confirm, toast } = useDialogs()
  const [flt, setFlt] = useState({ q: '' }); const [page, setPage] = useState(1)
  const paged = usePaged<Reminder>('reminders', flt, page); const data = paged.data?.results ?? []
  const [f, setF] = useState({ title: '', time: '08:00', type: 'general' })
  const add = useMutation({
    mutationFn: () => P.create('reminders', { reminder_type: f.type, title: f.title, schedule: { times: [f.time] } }),
    onSuccess: () => { setF({ ...f, title: '' }); inv() },
  })
  const toggle = useMutation({ mutationFn: (r: Reminder) => P.patch('reminders', r.id, { enabled: !r.enabled }), onSuccess: inv })
  const del = useMutation({ mutationFn: (id: number) => P.remove('reminders', id), onSuccess: inv })
  const now = useMutation({
    mutationFn: (id: number) => api(`/personal/reminders/${id}/remind-now/`, { method: 'POST', json: {} }),
    onSuccess: () => { toast('Reminder sent', 'It also appears in Notifications.', 'success'); inv() },
  })
  return (
    <Card title="Reminders">
      <p className="mb-2 text-xs text-slate-600">Reminders pop up in the app at their time automatically (while Falcon is open), and you can fire one any time. Medication reminders store a name and schedule only — no dosing or medical advice.</p>
      <form className="mb-3 grid gap-2 sm:grid-cols-4" onSubmit={(e) => { e.preventDefault(); if (f.title) add.mutate() }}>
        <Field label="Name" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
        <Field label="Time" type="time" value={f.time} onChange={(e) => setF({ ...f, time: e.target.value })} />
        <label className="text-sm"><span className="mb-1 block font-medium">Type</span>
          <select className="w-full rounded-lg border border-slate-300 px-3 py-2" value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })}>
            <option value="general">General</option><option value="medication">Medication</option><option value="followup">Follow-up</option>
          </select></label>
        <Button type="submit" className="self-end">Add</Button>
      </form>
      <input aria-label="Search reminders" className={`${inputCls} mb-3`} placeholder="Search…" value={flt.q} onChange={(e) => { setFlt({ q: e.target.value }); setPage(1) }} />
      <ul className="space-y-2 text-sm">
        {data.map((r) => (
          <li key={r.id} className={`flex flex-wrap items-center gap-2 rounded-xl border border-l-4 bg-white p-3 ${r.enabled ? 'border-l-amber-500' : 'border-l-slate-300 opacity-70'}`}>
            <span className="min-w-0 flex-1">{r.title} <Badge>{r.reminder_type}</Badge> <span className="text-slate-500">{r.schedule.times.join(', ')}</span></span>
            <Button className="bg-amber-600 !px-3 !py-1.5 text-sm" onClick={() => now.mutate(r.id)}>Remind me now</Button>
            <Button className="bg-slate-600 !px-3 !py-1.5 text-sm" onClick={() => toggle.mutate(r)}>{r.enabled ? 'Pause' : 'Resume'}</Button>
            <Button className="bg-rose-600 !px-3 !py-1.5 text-sm" aria-label={`Delete ${r.title}`}
              onClick={async () => { if (await confirm({ title: 'Delete this reminder?', message: `"${r.title}" will stop firing.`, confirmLabel: 'Delete', danger: true })) del.mutate(r.id) }}>Delete</Button>
          </li>
        ))}
        {data.length === 0 && <li className="text-slate-500">{paged.data ? 'No reminders yet.' : 'Loading…'}</li>}
      </ul>
      {paged.data && <Pager page={paged.data.page} pages={paged.data.pages} count={paged.data.count} onPage={setPage} />}
    </Card>
  )
}

export function Reflection() {
  const [text, setText] = useState(''); const [msg, setMsg] = useState('')
  const today = new Date().toISOString().slice(0, 10)
  const save = useMutation({
    mutationFn: () => P.create('reflections', { date: today, text }),
    onSuccess: () => setMsg('Saved.'), onError: () => setMsg('A reflection for today already exists.'),
  })
  return (
    <Card title="Daily reflection">
      <textarea aria-label="Reflection" className="mb-2 w-full rounded border p-2" rows={4} value={text} onChange={(e) => setText(e.target.value)} />
      <Button onClick={() => text && save.mutate()}>Save</Button> <span className="ml-2 text-sm">{msg}</span>
    </Card>
  )
}

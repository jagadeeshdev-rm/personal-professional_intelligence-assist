import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api } from '../shared/api'
import { Button, Card } from '../shared/Card'
import { useDialogs } from '../shared/Dialogs'
import { P, type Task } from './api'

const KEY = 'falcon.focus'
type Saved = { endsAt: number | null; total: number; taskId: number | null; left: number | null }
const load = (): Saved => { try { return { endsAt: null, total: 25 * 60, taskId: null, left: null, ...JSON.parse(localStorage.getItem(KEY) ?? '{}') } } catch { return { endsAt: null, total: 1500, taskId: null, left: null } } }

export function Focus() {
  const qc = useQueryClient(); const { confirm, toast } = useDialogs()
  const [s, setS] = useState<Saved>(load); const [now, setNow] = useState(Date.now())
  const finished = useRef(false)
  const tasks = useQuery({ queryKey: ['personal', 'focus-tasks'], queryFn: () => api<{ results: Task[] }>('/personal/tasks/?page=1&page_size=50&status=todo,partial&sort=priority') })
  const done = useMutation({ mutationFn: (id: number) => P.taskStatus(id, { status: 'complete' }), onSuccess: () => void qc.invalidateQueries({ queryKey: ['personal'] }) })
  const save = (n: Saved) => { setS(n); localStorage.setItem(KEY, JSON.stringify(n)) }

  const running = s.endsAt !== null
  const left = running ? Math.max(0, Math.round((s.endsAt! - now) / 1000)) : (s.left ?? s.total)
  useEffect(() => { if (!running) return; const t = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(t) }, [running])
  useEffect(() => {
    if (!running || left > 0 || finished.current) return
    finished.current = true
    const taskId = s.taskId
    save({ ...s, endsAt: null, left: null })
    const n = Number(localStorage.getItem('falcon.focus.count') ?? 0) + 1; localStorage.setItem('falcon.focus.count', String(n))
    toast('Focus session complete 🎉', 'Take a short break.', 'success')
    if (taskId) void confirm({ title: 'Session done. Is the task finished?', confirmLabel: 'Mark task done' }).then((y) => { if (y) done.mutate(taskId) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [left, running])

  const start = () => { finished.current = false; setNow(Date.now()); save({ ...s, endsAt: Date.now() + left * 1000, left: null }) }
  const pause = () => save({ ...s, endsAt: null, left })
  const reset = () => save({ ...s, endsAt: null, left: null })
  const setLen = (m: number) => { if (!running) save({ ...s, total: m * 60, left: null }) }

  const R = 90; const C = 2 * Math.PI * R; const frac = s.total ? left / s.total : 0
  const mm = String(Math.floor(left / 60)).padStart(2, '0'); const ss = String(left % 60).padStart(2, '0')
  const sessions = Number(localStorage.getItem('falcon.focus.count') ?? 0)
  return (
    <div className="grid gap-6 lg:grid-cols-5">
      <div className="lg:col-span-3"><Card title="Focus timer" accent="from-rose-500 to-orange-500">
        <div className="flex flex-col items-center py-4">
          <svg viewBox="0 0 220 220" className="h-64 w-64" role="timer" aria-label={`${mm} minutes ${ss} seconds left`}>
            <defs><linearGradient id="fg" x1="0" x2="1"><stop offset="0%" stopColor="#f43f5e" /><stop offset="100%" stopColor="#f59e0b" /></linearGradient></defs>
            <circle cx="110" cy="110" r={R} fill="none" stroke="#f1f5f9" strokeWidth="14" />
            <circle cx="110" cy="110" r={R} fill="none" stroke="url(#fg)" strokeWidth="14" strokeLinecap="round"
              strokeDasharray={`${frac * C} ${C}`} transform="rotate(-90 110 110)" style={{ transition: 'stroke-dasharray .5s linear' }} />
            <text x="110" y="122" textAnchor="middle" className="fill-slate-800 text-[44px] font-bold">{mm}:{ss}</text>
          </svg>
          <div className="mb-4 flex gap-2">
            {[15, 25, 50].map((m) => (
              <button key={m} disabled={running} onClick={() => setLen(m)}
                className={`rounded-full px-4 py-1.5 text-sm font-medium ${s.total === m * 60 ? 'bg-slate-900 text-white' : 'border border-slate-300 bg-white text-slate-600'} disabled:opacity-50`}>{m} min</button>
            ))}
          </div>
          <div className="flex gap-2">
            {running ? <Button className="bg-amber-500" onClick={pause}>Pause</Button> : <Button className="bg-gradient-to-r from-rose-500 to-orange-500" onClick={start}>{left < s.total ? 'Resume' : 'Start focus'}</Button>}
            <Button className="bg-slate-500" onClick={reset}>Reset</Button>
          </div>
          <p className="mt-4 text-sm text-slate-500">Sessions finished: <b className="text-slate-800">{sessions}</b></p>
        </div>
      </Card></div>
      <div className="lg:col-span-2"><Card title="Focus on" accent="from-violet-500 to-fuchsia-500">
        <p className="mb-2 text-sm text-slate-500">Pick one task. Finish it before the ring empties.</p>
        <ul className="max-h-80 space-y-2 overflow-y-auto">
          {(tasks.data?.results ?? []).map((t) => (
            <li key={t.id}>
              <button onClick={() => save({ ...s, taskId: t.id })}
                className={`w-full rounded-xl border p-3 text-left text-sm transition ${s.taskId === t.id ? 'border-violet-500 bg-violet-50 ring-2 ring-violet-200' : 'border-slate-200 hover:bg-slate-50'}`}>
                <span className="font-medium text-slate-800">{t.title}</span>
                <span className="ml-2 text-xs text-slate-400">P{t.priority}</span>
              </button>
            </li>
          ))}
          {tasks.data && tasks.data.results.length === 0 && <li className="text-sm text-slate-500">No open tasks. Nice.</li>}
        </ul>
      </Card></div>
    </div>
  )
}

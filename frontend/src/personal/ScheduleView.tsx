import FullCalendar from '@fullcalendar/react'
import dayGridPlugin from '@fullcalendar/daygrid'
import interactionPlugin from '@fullcalendar/interaction'
import listPlugin from '@fullcalendar/list'
import timeGridPlugin from '@fullcalendar/timegrid'
import type { EventDropArg, EventSourceFuncArg } from '@fullcalendar/core'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ApiError, api } from '../shared/api'
import { Banner } from '../shared/Tabs'
import { P, type Block, type Conflict, type Task } from './api'

const COLORS = { task: '#7c3aed', done: '#94a3b8', routine: '#0d9488', reminder: '#f59e0b', event: '#475569' }
type Picked = { kind: 'task' | 'routine' | 'reminder' | 'event'; id: number; title: string; when: string; date?: string; task?: Task; status?: string }

// local calendar date (not UTC) so Monday-anchored weeks line up with the API
const localDate = (x: Date) =>
  `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`

export function ScheduleView() {
  const [warning, setWarning] = useState<string>('')
  const [sel, setSel] = useState<Picked | null>(null)
  const [hidden, setHidden] = useState<Record<string, boolean>>({})
  const hiddenRef = useRef(hidden)
  useEffect(() => { hiddenRef.current = hidden; cal.current?.getApi().refetchEvents() }, [hidden])
  const qc = useQueryClient()
  const cal = useRef<FullCalendar>(null)
  // Any change to personal data (chat, tasks page, sync, 30 s live refresh) re-reads the calendar. Debounced.
  useEffect(() => {
    let t: ReturnType<typeof setTimeout> | undefined
    const off = qc.getQueryCache().subscribe((ev) => {
      if (ev.type === 'updated' && ev.action.type === 'invalidate' && ev.query.queryKey[0] === 'personal') {
        clearTimeout(t); t = setTimeout(() => cal.current?.getApi().refetchEvents(), 300)
      }
    })
    return () => { off(); clearTimeout(t) }
  }, [qc])

  const finish = useMutation({
    mutationFn: async (p: Picked) => p.kind === 'task'
      ? P.taskStatus(p.id, { status: 'complete' })
      : api(`/personal/routines/${p.id}/occurrence/`, { method: 'POST', json: { date: p.date, status: 'complete' } }),
    onSuccess: () => { setSel(null); void qc.invalidateQueries({ queryKey: ['personal'] }) },
  })
  const hhmm = (d: Date) => d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

  const load = async (arg: EventSourceFuncArg) => {
    const days = (arg.end.getTime() - arg.start.getTime()) / 86_400_000
    const view = days <= 1.5 ? 'day' : days <= 8 ? 'week' : days <= 20 ? 'agenda' : 'month'
    const d = localDate(arg.start)
    const s = await P.schedule(view, d)
    const all = [
      ...s.blocks.map((b) => {
        const t = b.object_type === 'task' ? s.tasks.find((x) => x.id === b.object_id) : undefined
        if (t) {
          const done = t.status === 'complete'
          return { id: `b-${b.id}`, title: `${done ? '✓' : '🗓'} ${b.title}`, start: b.start_at, end: b.end_at, editable: true, classNames: [done ? 'ev-done' : 'ev-task'],
            extendedProps: { pick: { kind: 'task', id: t.id, title: t.title, when: `${hhmm(new Date(b.start_at))} – ${hhmm(new Date(b.end_at))} (planned)`, task: t, status: t.status } satisfies Picked } }
        }
        return ({
        id: `b-${b.id}`, title: (b.is_protected ? '🔒 ' : '') + b.title, start: b.start_at, end: b.end_at,
        editable: true, classNames: [b.is_protected ? 'ev-protected' : 'ev-event'],
        extendedProps: { pick: { kind: 'event', id: b.id, title: b.title, when: `${hhmm(new Date(b.start_at))} – ${hhmm(new Date(b.end_at))}` } satisfies Picked },
      }) }),
      ...(() => {
        const out: object[] = []
        for (let t = new Date(arg.start); t < arg.end; t.setDate(t.getDate() + 1)) {
          for (const r of s.reminders) for (const tm of r.schedule.times ?? []) {
            out.push({ id: `m-${r.id}-${localDate(t)}-${tm}`, title: `🔔 ${r.title}`, start: `${localDate(t)}T${tm}`, end: new Date(new Date(`${localDate(t)}T${tm}`).getTime() + 20 * 60_000).toISOString(), editable: false, classNames: ['ev-reminder'],
              extendedProps: { pick: { kind: 'reminder', id: r.id, title: r.title, when: tm } satisfies Picked } })
          }
        }
        return out
      })(),
      ...s.routines.filter((r) => r.start_time).map((r) => ({
        id: `r-${r.routine_id}-${r.date}`, title: `${r.status === 'complete' ? '✓' : '↻'} ${r.title}`,
        start: `${r.date}T${r.start_time}`, editable: false, classNames: [r.status === 'complete' ? 'ev-done' : 'ev-routine'],
        extendedProps: { pick: { kind: 'routine', id: r.routine_id, title: r.title, when: `${r.date} ${r.start_time}`, date: r.date, status: r.status } satisfies Picked },
      })),
      ...s.tasks.filter((t) => !s.blocks.some((b) => b.object_type === 'task' && b.object_id === t.id)).map((t) => {
        const done = t.status === 'complete'
        const base = { id: `t-${t.id}`, title: `${done ? '✓' : '☐'} ${t.title}`, editable: false, classNames: [done ? 'ev-done' : 'ev-task'], extendedProps: { pick: { kind: 'task', id: t.id, title: t.title, when: t.due_at ? hhmm(new Date(t.due_at)) : t.current_date, task: t, status: t.status } satisfies Picked } }
        if (!t.due_at) return { ...base, start: t.current_date, allDay: true }
        const end = new Date(new Date(t.due_at).getTime() + (t.estimate_minutes ?? 30) * 60_000)
        return { ...base, start: t.due_at, end: end.toISOString() }
      }),
    ]
    return all.filter((e) => !hiddenRef.current[(e as { extendedProps?: { pick?: Picked } }).extendedProps?.pick?.kind ?? ''])
  }

  const onDrop = async (info: EventDropArg) => {
    if (!info.event.id.startsWith('b-')) return info.revert()
    const id = Number(info.event.id.slice(2))
    try {
      const res = await api<{ block: Block; conflicts: Conflict[] }>(`/personal/blocks/${id}/`, {
        method: 'PATCH',
        json: { start_at: info.event.start!.toISOString(), end_at: (info.event.end ?? info.event.start!).toISOString() },
      })
      setWarning(res.conflicts.length
        ? `Conflict with: ${res.conflicts.map((c) => c.title + (c.is_protected ? ' (protected)' : '')).join(', ')}`
        : '')
    } catch (e) {
      info.revert()
      setWarning(e instanceof ApiError ? 'Could not move block.' : 'Network error')
    }
  }

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-2" aria-label="Show on calendar">
        {([['task', '✅ Tasks', COLORS.task], ['routine', '🔁 Routines', COLORS.routine], ['reminder', '🔔 Reminders', COLORS.reminder], ['event', '📅 Events', COLORS.event]] as const).map(([k, l, c]) => (
          <button key={k} aria-pressed={!hidden[k]} onClick={() => setHidden({ ...hidden, [k]: !hidden[k] })} className="cal-chip"
            style={hidden[k] ? undefined : { background: `${c}1f`, color: c, borderColor: `${c}55` }}>{l}</button>
        ))}
        <span className="ml-auto text-xs text-slate-400">Click a chip to show or hide · click an entry for details</span>
      </div>
      {warning && <Banner tone="warn">{warning}</Banner>}
      <FullCalendar
        ref={cal}
        eventContent={(a) => a.view.type.startsWith('list') ? undefined : (
          <div className="ev-in">{a.timeText && <span className="ev-time">{a.timeText}</span>}<span className="ev-title">{a.event.title}</span></div>
        )}
        scrollTime={`${String(Math.max(0, new Date().getHours() - 1)).padStart(2, '0')}:00:00`}
        slotDuration="00:30:00"
        slotLabelInterval="01:00"
        slotLabelFormat={{ hour: 'numeric', minute: '2-digit', hour12: true }}
        eventTimeFormat={{ hour: 'numeric', minute: '2-digit', hour12: true }}
        dayHeaderFormat={{ weekday: 'short', day: 'numeric' }}
        eventMinHeight={26}
        slotEventOverlap={false}
        allDayText="All day"
        expandRows
        eventClick={(i) => { const p = i.event.extendedProps.pick as Picked | undefined; if (p) setSel(p) }}
        plugins={[dayGridPlugin, timeGridPlugin, listPlugin, interactionPlugin]}
        firstDay={1}
        initialView="timeGridDay"
        headerToolbar={typeof window !== 'undefined' && window.innerWidth < 640
          ? { left: 'prev,next', center: 'title', right: 'timeGridDay,listWeek' }
          : { left: 'prev,next today', center: 'title', right: 'timeGridDay,timeGridWeek,dayGridMonth,listWeek' }}
        buttonText={{ timeGridDay: 'Day', timeGridWeek: 'Week', dayGridMonth: 'Month', listWeek: 'Agenda' }}
        dayMaxEvents={3}
        dayHeaderContent={(a) => a.view.type.startsWith('timeGrid') ? (
          <div className="dh"><span className="dh-wd">{a.date.toLocaleDateString([], { weekday: 'short' })}</span><span className={`dh-d ${a.isToday ? 'dh-today' : ''}`}>{a.date.getDate()}</span></div>
        ) : undefined}
        events={load}
        eventDrop={onDrop}
        editable
        height={typeof window !== 'undefined' && window.innerWidth < 640 ? '70vh' : '72vh'}
        nowIndicator
      />
      {sel && createPortal(
        <div className="fixed inset-0 z-[90] flex items-center justify-center bg-slate-950/50 p-4" onMouseDown={(e) => { if (e.target === e.currentTarget) setSel(null) }}>
          <div role="dialog" aria-modal="true" aria-label={sel.title} className="w-full max-w-sm rounded-2xl bg-white p-5 shadow-2xl">
            <span className="rounded-full px-2 py-0.5 text-xs font-medium text-white" style={{ background: sel.kind === 'task' ? COLORS.task : sel.kind === 'routine' ? COLORS.routine : sel.kind === 'reminder' ? COLORS.reminder : COLORS.event }}>
              {sel.kind === 'event' ? 'Calendar event' : sel.kind[0].toUpperCase() + sel.kind.slice(1)}
            </span>
            <h3 className="mt-2 text-lg font-semibold text-slate-900">{sel.title}</h3>
            <p className="text-sm text-slate-500">{sel.when}{sel.status ? ` · ${sel.status === 'complete' ? 'completed' : sel.status === 'planned' ? 'planned' : sel.status}` : ''}</p>
            {sel.kind === 'task' && (
              <p className="mt-3 whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-sm text-slate-700">{sel.task?.notes?.trim() || 'No description.'}</p>
            )}
            <div className="mt-5 flex justify-end gap-2">
              <button onClick={() => setSel(null)} className="rounded-lg bg-slate-100 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-200">Close</button>
              {(sel.kind === 'task' || sel.kind === 'routine') && (
                <button disabled={sel.status === 'complete' || finish.isPending} onClick={() => finish.mutate(sel)}
                  className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50">
                  {sel.status === 'complete' ? 'Completed ✓' : 'Mark completed'}
                </button>
              )}
            </div>
          </div>
        </div>,
        document.body,
      )}
    </div>
  )
}

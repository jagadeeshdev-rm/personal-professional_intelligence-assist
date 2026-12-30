import type { ReactNode } from 'react'

export function Tabs({ tabs, value, onChange }: { tabs: string[]; value: string; onChange: (t: string) => void }) {
  return (
    <div role="tablist" className="mb-4 flex flex-wrap gap-2">
      {tabs.map((t) => (
        <button key={t} role="tab" aria-selected={t === value} onClick={() => onChange(t)}
          className={`rounded-full px-4 py-1.5 text-sm font-medium transition ${t === value ? 'bg-gradient-to-r from-indigo-600 to-violet-600 text-white shadow' : 'border border-slate-300 bg-white text-slate-700 hover:border-indigo-300 hover:bg-indigo-50'}`}>
          {t}
        </button>
      ))}
    </div>
  )
}

export function Banner({ children, tone = 'info' }: { children: ReactNode; tone?: 'info' | 'warn' }) {
  const c = tone === 'warn' ? 'border-amber-300 bg-amber-50 text-amber-900' : 'border-sky-200 bg-sky-50 text-sky-900'
  return <div role="status" className={`mb-3 flex items-start gap-2 rounded-xl border px-3 py-2 text-sm ${c}`}><span aria-hidden>{tone === 'warn' ? '⚠️' : 'ℹ️'}</span><span>{children}</span></div>
}

const TONES: Record<string, string> = {
  complete: 'bg-emerald-100 text-emerald-800', completed: 'bg-emerald-100 text-emerald-800', approved: 'bg-emerald-100 text-emerald-800', active: 'bg-emerald-100 text-emerald-800', done: 'bg-emerald-100 text-emerald-800',
  partial: 'bg-amber-100 text-amber-800', pending: 'bg-amber-100 text-amber-800', in_progress: 'bg-sky-100 text-sky-800', 'in progress': 'bg-sky-100 text-sky-800',
  postponed: 'bg-indigo-100 text-indigo-800', todo: 'bg-slate-100 text-slate-700',
  skipped: 'bg-rose-100 text-rose-800', rejected: 'bg-rose-100 text-rose-800', cancelled: 'bg-rose-100 text-rose-800', overdue: 'bg-rose-100 text-rose-800',
  medication: 'bg-pink-100 text-pink-800', general: 'bg-slate-100 text-slate-700', followup: 'bg-sky-100 text-sky-800',
}
export function Badge({ children }: { children: ReactNode }) {
  const tone = TONES[String(children).toLowerCase()] ?? 'bg-violet-100 text-violet-800'
  return <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${tone}`}>{children}</span>
}

// shared/ = design system only. No data fetching, no private state.
import type { ReactNode } from 'react'

const ACCENTS = [
  'from-indigo-500 to-violet-500', 'from-teal-500 to-emerald-500', 'from-fuchsia-500 to-pink-500',
  'from-amber-500 to-orange-500', 'from-sky-500 to-blue-500', 'from-rose-500 to-red-500',
]
const accentFor = (s: string) => ACCENTS[[...s].reduce((n, c) => n + c.charCodeAt(0), 0) % ACCENTS.length]

export function Card({ title, children, accent }: { title: string; children: ReactNode; accent?: string }) {
  return (
    <section className="fade-up relative overflow-hidden rounded-2xl border border-slate-200/80 bg-white p-4 pt-5 shadow-sm shadow-indigo-100/60 sm:p-5 sm:pt-6">
      <div className={`absolute inset-x-0 top-0 h-1.5 bg-gradient-to-r ${accent ?? accentFor(title)}`} />
      <h2 className="mb-3 flex items-center gap-2 text-lg font-semibold tracking-tight text-slate-800">
        <span className={`inline-block h-5 w-1.5 rounded-full bg-gradient-to-b ${accent ?? accentFor(title)}`} />{title}
      </h2>
      {children}
    </section>
  )
}

export function PageHero({ emoji, title, subtitle, grad }: { emoji: string; title: string; subtitle: string; grad: string }) {
  return (
    <header className={`fade-up relative mb-6 overflow-hidden rounded-3xl bg-gradient-to-br ${grad} p-5 text-white shadow-lg sm:p-7`}>
      <div className="absolute -right-8 -top-14 h-48 w-48 rounded-full bg-white/10" />
      <div className="absolute -bottom-16 right-28 h-40 w-40 rounded-full bg-white/10" />
      <div className="relative flex items-center gap-4">
        <span className="grid h-14 w-14 shrink-0 place-items-center rounded-2xl bg-white/20 text-3xl backdrop-blur" aria-hidden>{emoji}</span>
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">{title}</h1>
          <p className="text-sm text-white/80">{subtitle}</p>
        </div>
      </div>
    </header>
  )
}

export function Field(props: React.InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  const { label, ...rest } = props
  return (
    <label className="mb-3 block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      <input className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-slate-900 placeholder:text-slate-400 transition focus:border-indigo-500 focus:outline-none focus:ring-4 focus:ring-indigo-100" {...rest} />
    </label>
  )
}

export function Button({ className = '', ...p }: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  const bg = /bg-/.test(className) ? '' : 'bg-gradient-to-r from-indigo-600 to-violet-600'
  return <button className={`rounded-xl px-4 py-2 font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-md hover:brightness-110 active:translate-y-0 disabled:translate-y-0 disabled:opacity-50 disabled:shadow-none ${bg} ${className}`} {...p} />
}

export function ErrorText({ children }: { children?: ReactNode }) {
  return children ? <p role="alert" className="mb-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{children}</p> : null
}

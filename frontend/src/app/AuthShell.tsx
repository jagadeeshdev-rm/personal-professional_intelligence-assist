import type { ReactNode } from 'react'
import { Chatbot } from '../assistant/Chatbot'

export const APP_NAME = 'Falcon Intelligence'
export const APP_TAGLINE = 'Personal & Professional Intelligence Platform'

const points = [
  { t: 'Two workspaces, one sign-in', d: 'Switch between your private Personal space and your organization’s Professional space. They never mix.' },
  { t: 'Personal data stays yours', d: 'Owner-only by design. No manager, admin or report can read your personal tasks, calendar or notes.' },
  { t: 'AI that proposes, you decide', d: 'Turn email and calendar into suggested tasks with clear reasons. Nothing is created without your approval.' },
  { t: 'Clear team visibility', d: 'Assignments, approvals and reports for professional work, built on facts, not rankings.' },
]

export function AuthShell({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <aside className="relative hidden overflow-hidden bg-gradient-to-br from-slate-950 via-indigo-950 to-slate-900 p-12 text-slate-100 lg:flex lg:flex-col lg:justify-between">
        <div aria-hidden className="pointer-events-none absolute -top-32 -right-24 h-96 w-96 rounded-full bg-indigo-500/20 blur-3xl" />
        <div aria-hidden className="pointer-events-none absolute -bottom-32 -left-24 h-96 w-96 rounded-full bg-teal-400/10 blur-3xl" />
        <div className="relative flex items-center gap-3">
          <img src="/falcon-logo.webp" alt="Falcon Intelligence" className="h-16 w-auto rounded-xl" />
        </div>
        <div className="relative max-w-lg">
          <p className="mb-3 text-sm font-medium uppercase tracking-widest text-teal-300">{APP_TAGLINE}</p>
          <h1 className="text-4xl font-semibold leading-tight tracking-tight">Your work and your life, organized, without crossing the line between them.</h1>
          <ul className="mt-10 space-y-5">
            {points.map((p) => (
              <li key={p.t} className="flex gap-3">
                <span aria-hidden className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-teal-300" />
                <div><p className="font-medium">{p.t}</p><p className="text-sm text-slate-300">{p.d}</p></div>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-xs text-slate-400">Privacy first. Personal data is never visible to managers or administrators.</p>
      </aside>
      <main className="flex items-center justify-center bg-slate-50 px-6 py-12">
        <div className="w-full max-w-md">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <img src="/falcon-logo.webp" alt={APP_NAME} className="h-14 w-auto rounded-lg" />
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
            <h2 className="text-2xl font-semibold tracking-tight text-slate-900">{title}</h2>
            {subtitle && <p className="mt-1 mb-6 text-sm text-slate-500">{subtitle}</p>}
            {!subtitle && <div className="mb-6" />}
            {children}
          </div>
        </div>
      </main>
      <Chatbot mode="public" />
    </div>
  )
}

import { useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../app/auth'
import { Chatbot } from '../assistant/Chatbot'
import { RouteHero, SideNav, type HeroMeta, type NavItem } from '../shared/nav'
import { useLive } from '../shared/useLive'

const NAV: NavItem[] = [
  { to: '/professional', label: 'My work', icon: '💼', end: true },
  { to: '/professional/reports', label: 'Reports', icon: '📊' },
  { to: '/professional/approvals', label: 'Approvals', icon: '🛡️' },
  { to: '/professional/suggestions', label: 'AI suggestions', icon: '✨' },
  { to: '/professional/notifications', label: 'Notifications', icon: '📬' },
  { to: '/professional/connections', label: 'Connections', icon: '🔗' },
]
const HERO: Record<string, HeroMeta> = {
  '/professional/reports': { emoji: '📊', title: 'Reports', subtitle: 'Facts first, interpretation clearly separate.', grad: 'from-indigo-600 via-blue-600 to-sky-600' },
  '/professional/approvals': { emoji: '🛡️', title: 'Approvals', subtitle: 'Deadline requests waiting on a decision.', grad: 'from-emerald-600 via-teal-600 to-cyan-600' },
  '/professional/suggestions': { emoji: '✨', title: 'AI suggestions', subtitle: 'Proposed from your work mail. You decide.', grad: 'from-fuchsia-600 via-violet-600 to-indigo-600' },
  '/professional/notifications': { emoji: '📬', title: 'Notifications', subtitle: 'Everything that needs your attention.', grad: 'from-sky-500 via-blue-600 to-indigo-600' },
  '/professional/connections': { emoji: '🔗', title: 'Connections', subtitle: 'Your work accounts, read-only.', grad: 'from-slate-700 via-indigo-700 to-violet-700' },
}


export function ProfessionalLayout() {
  const { me, logout } = useAuth()
  const [menu, setMenu] = useState(false)
  const { pathname } = useLocation()
  useLive('professional')
  return (
    <div className="app-bg min-h-screen lg:flex">
      <div className="sticky top-0 z-40 flex items-center justify-between bg-slate-950 px-4 py-2 text-white lg:hidden">
        <img src="/falcon-logo.webp" alt="Falcon Intelligence" className="h-10 w-auto rounded" />
        <button aria-label="Menu" aria-expanded={menu} onClick={() => setMenu(!menu)} className="rounded-lg px-3 py-2 text-xl hover:bg-white/10">{menu ? '✕' : '☰'}</button>
      </div>
      <aside className={`${menu ? 'flex' : 'hidden'} shrink-0 flex-col bg-gradient-to-b from-slate-950 via-indigo-950 to-slate-900 text-slate-200 lg:sticky lg:top-0 lg:flex lg:h-screen lg:w-64`}>
        <div className="hidden px-4 py-4 lg:block">
          <img src="/falcon-logo.webp" alt="Falcon Intelligence" className="h-24 w-auto rounded-xl" />
          <p className="mt-1 text-xs text-amber-300">Professional · organization</p>
        </div>
        <SideNav items={NAV} onNavigate={() => setMenu(false)} />
        <div className="border-t border-white/10 p-4 text-sm">
          <p className="truncate text-slate-300">{me?.full_name || me?.email}</p>
          <div className="mt-2 flex gap-3 text-xs">
            {!me?.account_type && <NavLink to="/" className="text-amber-300 hover:underline">Switch workspace</NavLink>}
            <button onClick={() => void logout()} className="text-slate-400 hover:text-white">Sign out</button>
          </div>
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-3 pb-24 sm:p-6 sm:pb-24 lg:p-8 lg:pb-24"><RouteHero metas={HERO} skip="/professional" /><div key={pathname} className="fade-up"><Outlet /></div></main>
      <Chatbot mode="workspace" />
    </div>
  )
}

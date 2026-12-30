import { useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../app/auth'
import { Chatbot } from '../assistant/Chatbot'
import { RouteHero, SideNav, type HeroMeta, type NavItem } from '../shared/nav'
import { useLive } from '../shared/useLive'

const NAV: NavItem[] = [
  { to: '/personal', label: 'Dashboard', icon: '🏠', end: true },
  { to: '/personal/calendar', label: 'Calendar', icon: '🗓️' },
  { to: '/personal/tasks', label: 'Tasks', icon: '✅' },
  { to: '/personal/focus', label: 'Focus', icon: '⏱️' },
  { to: '/personal/routines', label: 'Routines', icon: '🔁' },
  { to: '/personal/goals', label: 'Goals & habits', icon: '🎯' },
  { to: '/personal/reminders', label: 'Reminders', icon: '🔔' },
  { to: '/personal/reflection', label: 'Reflection', icon: '📓' },
  { to: '/personal/suggestions', label: 'AI suggestions', icon: '✨' },
  { to: '/personal/notifications', label: 'Notifications', icon: '📬' },
  { to: '/personal/connections', label: 'Connections', icon: '🔗' },
]
const HERO: Record<string, HeroMeta> = {
  '/personal/calendar': { emoji: '🗓️', title: 'Calendar', subtitle: 'Tasks, routines and reminders on one timeline.', grad: 'from-sky-600 via-indigo-600 to-violet-600' },
  '/personal/tasks': { emoji: '✅', title: 'Tasks', subtitle: 'Capture, filter and finish what matters.', grad: 'from-violet-600 via-purple-600 to-fuchsia-600' },
  '/personal/focus': { emoji: '⏱️', title: 'Focus mode', subtitle: 'One task. One timer. Nothing else.', grad: 'from-rose-600 via-orange-500 to-amber-500' },
  '/personal/routines': { emoji: '🔁', title: 'Routines', subtitle: 'Small habits, repeated on your schedule.', grad: 'from-teal-600 via-emerald-600 to-green-600' },
  '/personal/goals': { emoji: '🎯', title: 'Goals & habits', subtitle: 'Track progress toward what you want.', grad: 'from-amber-500 via-orange-500 to-rose-500' },
  '/personal/reminders': { emoji: '🔔', title: 'Reminders', subtitle: 'Gentle nudges, automatic or on demand.', grad: 'from-amber-500 via-orange-500 to-pink-500' },
  '/personal/reflection': { emoji: '📓', title: 'Daily reflection', subtitle: 'A quiet minute to look back.', grad: 'from-indigo-600 via-purple-600 to-pink-600' },
  '/personal/suggestions': { emoji: '✨', title: 'AI suggestions', subtitle: 'Proposed from your mail and calendar. You decide.', grad: 'from-fuchsia-600 via-violet-600 to-indigo-600' },
  '/personal/notifications': { emoji: '📬', title: 'Notifications', subtitle: 'Everything Falcon told you.', grad: 'from-sky-500 via-blue-600 to-indigo-600' },
  '/personal/connections': { emoji: '🔗', title: 'Connections', subtitle: 'Google and Microsoft, read-only and private.', grad: 'from-slate-700 via-indigo-700 to-violet-700' },
}


export function PersonalLayout() {
  const { me, logout } = useAuth()
  const [menu, setMenu] = useState(false)
  const { pathname } = useLocation()
  useLive('personal')
  return (
    <div className="app-bg min-h-screen lg:flex">
      <div className="sticky top-0 z-40 flex items-center justify-between bg-slate-950 px-4 py-2 text-white lg:hidden">
        <img src="/falcon-logo.webp" alt="Falcon Intelligence" className="h-10 w-auto rounded" />
        <button aria-label="Menu" aria-expanded={menu} onClick={() => setMenu(!menu)} className="rounded-lg px-3 py-2 text-xl hover:bg-white/10">{menu ? '✕' : '☰'}</button>
      </div>
      <aside className={`${menu ? 'flex' : 'hidden'} shrink-0 flex-col bg-gradient-to-b from-slate-950 via-indigo-950 to-slate-900 text-slate-200 lg:sticky lg:top-0 lg:flex lg:h-screen lg:w-64`}>
        <div className="hidden px-4 py-4 lg:block">
          <img src="/falcon-logo.webp" alt="Falcon Intelligence" className="h-24 w-auto rounded-xl" />
          <p className="mt-1 text-xs text-teal-300">Personal · private</p>
        </div>
        <SideNav items={NAV} onNavigate={() => setMenu(false)} />
        <div className="border-t border-white/10 p-4 text-sm">
          <p className="truncate text-slate-300">{me?.full_name || me?.email}</p>
          <div className="mt-2 flex gap-3 text-xs">
            {!me?.account_type && <NavLink to="/" className="text-teal-300 hover:underline">Switch workspace</NavLink>}
            <button onClick={() => void logout()} className="text-slate-400 hover:text-white">Sign out</button>
          </div>
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-3 pb-24 sm:p-6 sm:pb-24 lg:p-8 lg:pb-24"><RouteHero metas={HERO} skip="/personal" /><div key={pathname} className="fade-up"><Outlet /></div></main>
      <Chatbot mode="workspace" />
    </div>
  )
}

import { NavLink, useLocation } from 'react-router-dom'
import { PageHero } from './Card'

export type NavItem = { to: string; label: string; icon: string; end?: boolean }
export type HeroMeta = { emoji: string; title: string; subtitle: string; grad: string }

export function SideNav({ items, onNavigate }: { items: NavItem[]; onNavigate: () => void }) {
  return (
    <nav className="flex flex-col gap-1 px-3 py-3 lg:flex-1 lg:overflow-y-auto lg:py-0 lg:pb-3">
      {items.map((n) => (
        <NavLink key={n.to} to={n.to} end={n.end} onClick={onNavigate}
          className={({ isActive }) => `group flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition ${isActive ? 'bg-gradient-to-r from-indigo-500/40 to-violet-500/20 font-medium text-white shadow-inner ring-1 ring-white/15' : 'text-slate-300 hover:bg-white/10 hover:text-white'}`}>
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-white/10 text-base transition group-hover:scale-110" aria-hidden>{n.icon}</span>
          {n.label}
        </NavLink>
      ))}
    </nav>
  )
}

/** Gradient page header chosen by route; the dashboard/home route draws its own. */
export function RouteHero({ metas, skip }: { metas: Record<string, HeroMeta>; skip: string }) {
  const { pathname } = useLocation()
  if (pathname === skip) return null
  const m = metas[pathname]
  return m ? <PageHero {...m} /> : null
}

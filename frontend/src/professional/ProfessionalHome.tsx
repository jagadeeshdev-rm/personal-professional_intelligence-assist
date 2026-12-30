import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../shared/api'
import { Card } from '../shared/Card'
import { Tabs } from '../shared/Tabs'
import type { ProMe } from './api'
import { Projects } from './Projects'
import { Team } from './Team'
import { MyTasks } from './Tasks'

export function ProfessionalHome() {
  const { data, error } = useQuery({ queryKey: ['professional', 'me'], queryFn: () => api<ProMe>('/professional/me/') })
  const [tab, setTab] = useState('My work')
  if (error) return <Card title="My work">Cannot load professional workspace. Re-select it from the workspace chooser.</Card>
  if (!data) return <p>Loading…</p>
  const perms = new Set(data.permissions)
  const tabs = ['My work', 'Projects', ...(perms.has('professional.view_reports') ? ['Team'] : [])]
  return (
    <div>
      <header className="fade-up relative mb-6 overflow-hidden rounded-3xl bg-gradient-to-br from-indigo-700 via-violet-700 to-sky-600 p-6 text-white shadow-xl sm:p-8">
        <div className="absolute -right-10 -top-16 h-56 w-56 rounded-full bg-white/10" />
        <div className="absolute -bottom-20 right-24 h-48 w-48 rounded-full bg-sky-300/20" />
        <div className="relative">
          <p className="text-sm text-white/70">Professional workspace</p>
          <h1 className="text-3xl font-bold tracking-tight">{data.organization.name}</h1>
          <div className="mt-3 flex flex-wrap gap-2 text-sm">
            <span className="rounded-full bg-white/15 px-3 py-1 capitalize">{data.role.replace('_', ' ')}</span>
            {data.department && <span className="rounded-full bg-white/15 px-3 py-1">{data.department}</span>}
          </div>
        </div>
      </header>
      {!perms.has('professional.view_own') && <Card title="Limited access">Your membership has limited access. Ask your organization for assigned work.</Card>}
      {perms.has('professional.view_own') && (<>
        <Tabs tabs={tabs} value={tab} onChange={setTab} />
        {tab === 'My work' && <MyTasks />}
        {tab === 'Projects' && <Projects canManage={perms.has('professional.manage_projects')} />}
        {tab === 'Team' && <Team canReview={perms.has('professional.review')} />}
      </>)}
    </div>
  )
}

import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../shared/api'
import { Card } from '../shared/Card'
import { Badge, Banner } from '../shared/Tabs'
import type { Dashboard, Person } from './api'
import { TaskPanel } from './Tasks'

export function Team({ canReview }: { canReview: boolean }) {
  const [target, setTarget] = useState<number | null>(null)
  const [task, setTask] = useState<number | null>(null)
  const members = useQuery({ queryKey: ['professional', 'manager', 'members'], queryFn: () => api<(Person & { role: string; email: string })[]>('/manager/members/') })
  const dash = useQuery({
    queryKey: ['professional', 'manager', 'dashboard', target], enabled: target !== null,
    queryFn: () => api<Dashboard>(`/manager/members/${target}/dashboard/`),
  })
  return (
    <div className="grid gap-4 md:grid-cols-3">
      <Card title="People in your scope">
        <ul className="space-y-1">
          {(members.data ?? []).map((m) => (
            <li key={m.membership_id}><button className="w-full rounded border p-2 text-left hover:bg-slate-50" onClick={() => { setTarget(m.membership_id); setTask(null) }}>
              {m.name} <Badge>{m.role}</Badge></button></li>
          ))}
          {members.data?.length === 0 && <li className="text-sm text-slate-500">No one in your scope.</li>}
        </ul>
      </Card>
      <div className="md:col-span-2">
        {dash.data && (
          <>
            <Banner>{dash.data.banner} <span className="text-xs">(you are signed in as {dash.data.viewer.email}; professional data only)</span></Banner>
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="Tasks">
                <ul className="space-y-1 text-sm">
                  {dash.data.tasks.map((t) => <li key={t.id}><button className="underline" onClick={() => setTask(t.id)}>{t.title}</button> <Badge>{t.status}</Badge></li>)}
                </ul>
                {dash.data.blockers.length > 0 && <p className="mt-2 text-sm text-amber-800">Blocked: {dash.data.blockers.map((b) => `${b.title} (${b.blocked_reason})`).join('; ')}</p>}
                {dash.data.pending_reviews.length > 0 && <p className="mt-2 text-sm">Awaiting review: {dash.data.pending_reviews.length}</p>}
              </Card>
              {task && <TaskPanel id={task} canReview={canReview} />}
            </div>
          </>
        )}
        {dash.isError && <Card title="Unavailable">You do not have access to this person's professional workspace.</Card>}
      </div>
    </div>
  )
}

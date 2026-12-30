import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../shared/api'
import { Button, Card } from '../shared/Card'
import { Badge } from '../shared/Tabs'
import type { Project } from './api'

export function Projects({ canManage }: { canManage: boolean }) {
  const qc = useQueryClient(); const [name, setName] = useState(''); const [sel, setSel] = useState<number | null>(null)
  const list = useQuery({ queryKey: ['professional', 'projects'], queryFn: () => api<Project[]>('/professional/projects/') })
  const detail = useQuery({ queryKey: ['professional', 'project', sel], enabled: sel !== null, queryFn: () => api<Project>(`/professional/projects/${sel}/`) })
  const add = useMutation({ mutationFn: () => api('/professional/projects/', { method: 'POST', json: { name } }), onSuccess: () => { setName(''); qc.invalidateQueries({ queryKey: ['professional'] }) } })
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Card title="Projects">
        {canManage && (
          <form className="mb-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (name) add.mutate() }}>
            <input aria-label="Project name" className="flex-1 rounded border px-3 py-2" value={name} onChange={(e) => setName(e.target.value)} /><Button type="submit">Create</Button>
          </form>
        )}
        <ul className="space-y-1">{(list.data ?? []).map((p) => <li key={p.id}><button className="underline" onClick={() => setSel(p.id)}>{p.name}</button> <Badge>{p.status}</Badge></li>)}</ul>
      </Card>
      {detail.data && (
        <Card title={detail.data.name}>
          <h3 className="font-medium">Members</h3>
          <ul className="mb-2 text-sm">{detail.data.members?.map((m) => <li key={m.membership_id}>{m.name} <Badge>{m.project_role}</Badge></li>)}</ul>
          <h3 className="font-medium">Milestones</h3>
          <ul className="text-sm">{detail.data.milestones?.map((m) => <li key={m.id}>{m.title} <Badge>{m.status}</Badge> {m.target_date}</li>)}</ul>
        </Card>
      )}
    </div>
  )
}

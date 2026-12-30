import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError, api } from '../shared/api'
import { Card } from '../shared/Card'
import { type Proposal, ProposalsView } from '../shared/ProposalsView'
import type { Project, ProMe } from './api'

const KEY = ['professional', 'ai']

export function ProfessionalSuggestions() {
  const qc = useQueryClient()
  const [error, setError] = useState('')
  const [projectId, setProjectId] = useState<number | undefined>()
  const me = useQuery({ queryKey: ['professional', 'me'], queryFn: () => api<ProMe>('/professional/me/') })
  const canApprove = me.data?.permissions.includes('professional.manage_tasks') ?? false
  const list = useQuery({ queryKey: [...KEY, 'proposals'], queryFn: () => api<Proposal[]>('/ai/proposals/') })
  const projects = useQuery({ queryKey: ['professional', 'projects'], enabled: canApprove, queryFn: () => api<Project[]>('/professional/projects/') })
  const refresh = () => qc.invalidateQueries({ queryKey: KEY })
  const fail = (e: unknown) => setError(e instanceof ApiError ? String(e.body.code ?? e.message) : 'Request failed')

  if (me.data && !canApprove) {
    return <Card title="AI suggestions">Task suggestions are available to roles that can create tasks. Your suggestions stay private to you.</Card>
  }
  return (
    <ProposalsView
      title="AI task suggestions (private to you)"
      proposals={list.data ?? []}
      error={error}
      projects={projects.data}
      projectId={projectId}
      onProjectChange={setProjectId}
      canApprove={canApprove && !!projectId}
      onApprove={(id) => { setError(''); api(`/ai/proposals/${id}/approve/`, { method: 'POST', json: { project_id: projectId } }).then(refresh).catch(fail) }}
      onReject={(id, reason) => { api(`/ai/proposals/${id}/reject/`, { method: 'POST', json: { reason } }).then(refresh).catch(fail) }}
    />
  )
}

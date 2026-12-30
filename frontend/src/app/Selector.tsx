import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { ApiError, api } from '../shared/api'
import { Button, Card } from '../shared/Card'
import { useAuth } from './auth'

type WS = { personal: { onboarded: boolean }; professional: { available: boolean } }

export function Selector() {
  const nav = useNavigate(); const qc = useQueryClient(); const { me, logout } = useAuth()
  const { data } = useQuery({ queryKey: ['app', 'workspaces'], queryFn: () => api<WS>('/me/workspaces/'), staleTime: 0 })
  const choose = async (kind: 'personal' | 'professional') => {
    // Server re-authorizes on every switch; wipe the other tree's cache so nothing carries over.
    qc.removeQueries({ queryKey: [kind === 'personal' ? 'professional' : 'personal'] })
    try {
      await api('/workspaces/select/', { method: 'POST', json: { workspace: kind } })
      nav(`/${kind}`, { replace: true })
    } catch (e) {
      if (e instanceof ApiError && e.body.code === 'personal_not_onboarded') nav('/personal/onboarding', { replace: true })
      else if (e instanceof ApiError && e.body.code === 'no_organization_access') nav('/no-organization-access', { replace: true })
    }
  }
  // An account has one type, fixed at registration: go straight to its workspace.
  const fixed = me?.account_type
  useEffect(() => { if (fixed) void choose(fixed) }, [fixed]) // eslint-disable-line react-hooks/exhaustive-deps
  if (fixed) return <p className="p-8 text-slate-600">Opening your {fixed} dashboard…</p>
  return (
    <div className="app-bg grid min-h-screen place-items-center p-6"><div className="w-full max-w-md">
      <p className="mb-2 text-sm text-slate-600">Signed in as {me?.email}</p>
      <Card title="Choose workspace">
        <div className="flex gap-3">
          <Button className="bg-emerald-600" onClick={() => choose('personal')}>Personal Dashboard</Button>
          <Button className="bg-indigo-600" onClick={() => choose('professional')}>Professional Dashboard</Button>
        </div>
        {data && !data.professional.available && <p className="mt-3 text-xs text-slate-500">No active organization membership on this account.</p>}
      </Card>
      <Button className="mt-4 bg-slate-500" onClick={logout}>Sign out</Button>
    </div></div>
  )
}

export function NoOrgAccess() {
  const nav = useNavigate(); const { logout } = useAuth()
  return (
    <div className="app-bg grid min-h-screen place-items-center p-6"><div className="w-full max-w-md">
      <Card title="No organization access">
        This professional account has no active organization membership yet. Ask your organization administrator for an invitation, then open
        the link from the email while signed in. No organization data is shown.
        <div className="mt-4 flex gap-2"><Button onClick={() => nav('/')}>Retry</Button><Button className="bg-slate-500" onClick={logout}>Sign out</Button></div>
      </Card>
    </div></div>
  )
}

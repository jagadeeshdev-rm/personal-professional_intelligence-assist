import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ApiError, api } from '../shared/api'
import { Button, Card, ErrorText, Field } from '../shared/Card'

export function Onboarding() {
  const nav = useNavigate()
  const [tz, setTz] = useState(Intl.DateTimeFormat().resolvedOptions().timeZone); const [err, setErr] = useState('')
  const go = async () => {
    try {
      await api('/personal/onboard/', { method: 'POST', json: { timezone: tz } })
      await api('/workspaces/select/', { method: 'POST', json: { workspace: 'personal' } })
      nav('/personal')
    } catch (e) { setErr(e instanceof ApiError ? JSON.stringify(e.body) : 'Network error') }
  }
  return (
    <div className="app-bg grid min-h-screen place-items-center p-6"><div className="w-full max-w-sm"><Card title="Set up your Personal Dashboard">
      <ErrorText>{err}</ErrorText>
      <Field label="Timezone" value={tz} onChange={(e) => setTz(e.target.value)} />
      <Button onClick={go}>Create my workspace</Button>
    </Card></div></div>
  )
}

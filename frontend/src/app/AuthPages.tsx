import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ApiError, api } from '../shared/api'
import { Button, ErrorText, Field } from '../shared/Card'
import { AuthShell } from './AuthShell'
import { useAuth, type AccountType } from './auth'

const primary = 'w-full bg-indigo-600 py-2.5 font-medium hover:bg-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:ring-offset-2'
function AccountSelect({ value, onChange }: { value: AccountType; onChange: (v: AccountType) => void }) {
  return (
    <label className="mb-3 block text-sm">
      <span className="mb-1 block font-medium text-slate-700">Account type</span>
      <select aria-label="Account type" value={value} onChange={(e) => onChange(e.target.value as AccountType)}
        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200">
        <option value="personal">Personal: my private life dashboard</option>
        <option value="professional">Professional: my organization / work</option>
      </select>
    </label>
  )
}
const msg = (e: unknown) => {
  if (!(e instanceof ApiError)) return 'Cannot reach the server. Is the backend running?'
  if (typeof e.body.detail === 'string') return e.body.detail
  const parts = Object.entries(e.body).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(' ') : String(v)}`)
  return parts.length ? parts.join(' | ') : `Request failed (${e.status}). Is the backend running on the right port?`
}

export function Login() {
  const { refresh } = useAuth()
  const nav = useNavigate()
  const [email, setEmail] = useState(''); const [password, setPassword] = useState(''); const [err, setErr] = useState('')
  const [type, setType] = useState<AccountType>('personal')
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr('')
    try { await api('/auth/login/', { method: 'POST', json: { email, password, account_type: type } }); await refresh(); nav('/') }
    catch (x) { setErr(x instanceof ApiError && x.body.code === 'email_unverified' ? 'Please verify your email first.' : msg(x)) }
  }
  return (
    <AuthShell title="Welcome back" subtitle="Sign in to continue to your workspaces."><form onSubmit={submit}>
      <ErrorText>{err}</ErrorText>
      <AccountSelect value={type} onChange={setType} />
      <Field label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
      <Field label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
      <Button type="submit" className={primary}>Sign in</Button>
      <p className="mt-5 text-center text-sm text-slate-600">No account? <Link className="font-medium text-indigo-600 hover:underline" to="/register">Create one</Link></p>
    </form></AuthShell>
  )
}

export function Register() {
  const [f, setF] = useState<{ email: string; password: string; full_name: string; account_type: AccountType }>({ email: '', password: '', full_name: '', account_type: 'personal' }); const [err, setErr] = useState(''); const [done, setDone] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr('')
    try { await api('/auth/register/', { method: 'POST', json: f }); setDone(true) } catch (x) { setErr(msg(x)) }
  }
  if (done) return <AuthShell title="Check your email"><p className="text-sm text-slate-600">We sent a verification link to <b>{f.email}</b>. Open it, then <Link className="font-medium text-indigo-600 hover:underline" to="/login">sign in</Link>.</p></AuthShell>
  return (
    <AuthShell title="Create your account" subtitle="Start with a private Personal workspace."><form onSubmit={submit}>
      <ErrorText>{err}</ErrorText>
      <AccountSelect value={f.account_type} onChange={(v) => setF({ ...f, account_type: v })} />
      <Field label="Full name" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} />
      <Field label="Email" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} required />
      <Field label="Password" type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} required />
      <p className="mb-4 text-xs text-slate-500">By registering you accept the privacy terms. Personal data stays owner-only. An email works for one account type only.</p>
      <Button type="submit" className={primary}>Create account</Button>
      <p className="mt-5 text-center text-sm text-slate-600">Already registered? <Link className="font-medium text-indigo-600 hover:underline" to="/login">Sign in</Link></p>
    </form></AuthShell>
  )
}

export function VerifyEmail() {
  const [sp] = useSearchParams(); const [state, setState] = useState('Verifying…')
  useEffect(() => {
    api('/auth/verify-email/', { method: 'POST', json: { token: sp.get('token') ?? '' } })
      .then(() => setState('Email verified. You can sign in.')).catch(() => setState('Invalid or expired link.'))
  }, [sp])
  return <AuthShell title="Email verification"><p className="text-sm text-slate-600">{state} <Link className="font-medium text-indigo-600 hover:underline" to="/login">Sign in</Link></p></AuthShell>
}

export function AcceptInvite() {
  const [sp] = useSearchParams(); const nav = useNavigate(); const [err, setErr] = useState('')
  const accept = async () => {
    try { await api('/org/invites/accept/', { method: 'POST', json: { token: sp.get('token') ?? '' } }); nav('/') }
    catch (x) { setErr(msg(x)) }
  }
  return <AuthShell title="Join organization" subtitle="Accept your invitation to enter the Professional workspace."><ErrorText>{err}</ErrorText><Button onClick={accept} className={primary}>Accept invitation</Button></AuthShell>
}

// Presentational only: data and callbacks come from the personal/ or professional/ tree.
import { Button, Card, ErrorText } from './Card'
import { useDialogs } from './Dialogs'

export type Connection = {
  id: number; provider: 'google' | 'microsoft'; account_email: string; status: string
  last_sync_at: string | null; last_error: string; services: string[]
}

const LABEL: Record<string, string> = { google: 'Google', microsoft: 'Microsoft' }
const STATUS_STYLE: Record<string, string> = {
  active: 'bg-green-100 text-green-800', needs_reauth: 'bg-amber-100 text-amber-800', error: 'bg-red-100 text-red-800',
}

type Props = {
  title: string
  connections: Connection[]
  error?: string
  notice?: string
  busy?: boolean
  onConnect: (provider: 'google' | 'microsoft', services: string[]) => void
  onSync: (id: number) => void
  onDisconnect: (id: number, deleteData: boolean) => void
}

export function ConnectionsView({ title, connections, error, notice, busy, onConnect, onSync, onDisconnect }: Props) {
  const { confirm } = useDialogs()
  return (
    <Card title={title}>
      <ErrorText>{error}</ErrorText>
      {notice && <p role="status" className="mb-3 text-sm text-green-800">{notice}</p>}
      <p className="mb-3 text-sm text-slate-600">
        Read-only access. Only subject, sender, time and a short snippet are stored, never full message bodies.
        Connections belong to this workspace only.
      </p>
      <div className="mb-4 flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => onConnect('google', ['calendar'])}>Connect Google Calendar</Button>
        <Button disabled={busy} onClick={() => onConnect('google', ['calendar', 'mail'])}>Connect Google Calendar + Gmail</Button>
        <Button disabled={busy} onClick={() => onConnect('microsoft', ['calendar'])}>Connect Microsoft Calendar</Button>
        <Button disabled={busy} onClick={() => onConnect('microsoft', ['calendar', 'mail'])}>Connect Microsoft Calendar + Mail</Button>
      </div>
      {connections.length === 0 ? <p className="text-sm text-slate-500">No connections yet.</p> : (
        <ul className="divide-y divide-slate-200">
          {connections.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
              <div>
                <div className="font-medium">{LABEL[c.provider]} · {c.account_email || 'account'}</div>
                <div className="text-xs text-slate-500">
                  {c.services.join(' + ')} · {c.last_sync_at ? `synced ${new Date(c.last_sync_at).toLocaleString()}` : 'not synced yet'}
                  {c.last_error && ` · ${c.last_error}`}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className={`rounded px-2 py-1 text-xs ${STATUS_STYLE[c.status] ?? 'bg-slate-100'}`}>
                  {c.status === 'needs_reauth' ? 'needs reconnect' : c.status}
                </span>
                {c.status === 'active' && <span className="text-xs text-emerald-700">auto-sync on</span>}
                {c.status === 'active' && <Button className="bg-slate-600 !px-3 !py-1 text-sm" onClick={() => onSync(c.id)}>Sync now</Button>}
                <Button className="bg-red-700 !px-3 !py-1 text-sm" onClick={async () => {
                  if (!(await confirm({ title: 'Disconnect this account?', message: 'Access is revoked and syncing stops.', confirmLabel: 'Disconnect', danger: true }))) return
                  const del = await confirm({ title: 'Also delete imported items?', message: 'Removes emails and events already imported from this account. Tasks you created stay.', confirmLabel: 'Delete them', danger: true })
                  onDisconnect(c.id, del)
                }}>Disconnect</Button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

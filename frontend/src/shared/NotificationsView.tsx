// Presentational only.
import { Button, Card } from './Card'

export type Notice = { id: number; type: string; title: string; body: string; read: boolean; created_at: string }

export function NotificationsView({ items, unread, onRead, onReadAll }: {
  items: Notice[]; unread: number; onRead: (id: number) => void; onReadAll: () => void
}) {
  return (
    <Card title={`Notifications${unread ? ` (${unread} unread)` : ''}`}>
      {unread > 0 && <Button className="mb-3 bg-slate-600 !px-3 !py-1 text-sm" onClick={onReadAll}>Mark all read</Button>}
      {items.length === 0 ? <p className="text-sm text-slate-500">Nothing yet.</p> : (
        <ul className="divide-y divide-slate-200">
          {items.map((n) => (
            <li key={n.id} className={`flex items-start justify-between gap-2 py-2 ${n.read ? 'text-slate-500' : ''}`}>
              <div>
                <div className={n.read ? '' : 'font-medium'}>{n.title}</div>
                {n.body && <div className="text-sm">{n.body}</div>}
                <div className="text-xs text-slate-400">{new Date(n.created_at).toLocaleString()}</div>
              </div>
              {!n.read && <button className="text-xs underline" onClick={() => onRead(n.id)}>Mark read</button>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

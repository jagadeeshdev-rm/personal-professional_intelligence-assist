// Presentational only: data and callbacks come from the personal/ or professional/ tree.
import { Button, Card, ErrorText } from './Card'

export type Proposal = {
  id: number; approval_state: string; confidence: number; explanation: string
  payload: { tool: string; params: { title: string; description?: string; due_at?: string | null; estimate_minutes?: number | null; priority?: number } }
  evidence: { quote: string }[]; source: { id: number; title: string; sender: string } | null
  decided_by_policy: boolean; decision_reason: string; created_at: string
}

type Props = {
  title: string
  proposals: Proposal[]
  error?: string
  /** Professional approvals need a project chosen by the human. */
  projects?: { id: number; name: string }[]
  projectId?: number
  onProjectChange?: (id: number) => void
  canApprove: boolean
  onApprove: (id: number) => void
  onReject: (id: number, reason: string) => void
  footer?: React.ReactNode
}

export function ProposalsView({ title, proposals, error, projects, projectId, onProjectChange, canApprove, onApprove, onReject, footer }: Props) {
  const pending = proposals.filter((p) => p.approval_state === 'pending')
  const decided = proposals.filter((p) => p.approval_state !== 'pending').slice(0, 10)
  return (
    <Card title={title}>
      <ErrorText>{error}</ErrorText>
      <p className="mb-3 text-sm text-slate-600">
        AI suggestions come from your connected email. Nothing is created until you approve. Every suggestion links to its source and quote.
      </p>
      {projects && (
        <label className="mb-3 block text-sm">
          <span className="mr-2 font-medium">Create approved tasks in project</span>
          <select className="rounded border border-slate-300 px-2 py-1" value={projectId ?? ''} onChange={(e) => onProjectChange?.(Number(e.target.value))}>
            <option value="">Choose…</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
      )}
      {pending.length === 0 ? <p className="text-sm text-slate-500">No suggestions waiting.</p> : (
        <ul className="divide-y divide-slate-200">
          {pending.map((p) => (
            <li key={p.id} className="py-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="font-medium">{p.payload.params.title}</div>
                  <div className="text-xs text-slate-500">
                    confidence {Math.round(p.confidence * 100)}%
                    {p.payload.params.due_at && ` · due ${new Date(p.payload.params.due_at).toLocaleString()}`}
                    {p.payload.params.estimate_minutes && ` · ~${p.payload.params.estimate_minutes} min`}
                  </div>
                  <p className="mt-1 text-sm text-slate-700">{p.explanation}</p>
                  {p.source && <p className="text-xs text-slate-500">Source: “{p.source.title}” from {p.source.sender}</p>}
                  {p.evidence.map((e, i) => <blockquote key={i} className="mt-1 border-l-2 border-slate-300 pl-2 text-xs italic text-slate-600">{e.quote}</blockquote>)}
                </div>
                <div className="flex gap-2">
                  <Button disabled={!canApprove} className="bg-green-700 !px-3 !py-1 text-sm" onClick={() => onApprove(p.id)}>Approve</Button>
                  <Button className="bg-slate-600 !px-3 !py-1 text-sm" onClick={() => onReject(p.id, window.prompt('Reason (optional)') ?? '')}>Reject</Button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
      {decided.length > 0 && (
        <details className="mt-4 text-sm text-slate-600">
          <summary className="cursor-pointer">Recent decisions</summary>
          <ul className="mt-2 space-y-1">
            {decided.map((p) => <li key={p.id}>{p.approval_state}{p.decided_by_policy ? ' (auto, by your rule)' : ''}: {p.payload.params.title}{p.decision_reason && ` — ${p.decision_reason}`}</li>)}
          </ul>
        </details>
      )}
      {footer}
    </Card>
  )
}

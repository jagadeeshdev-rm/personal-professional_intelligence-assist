export type Person = { membership_id: number; name: string }
export type TaskSummary = { id: number; title: string; status: string; priority: number; project: { id: number; name: string }; assignee: Person | null; due_at: string | null; original_due_at: string | null; estimate_minutes: number | null; blocked_reason: string }
export type TaskDetail = TaskSummary & {
  description: string; acceptance_criteria: string; is_blocked_by_dependency: boolean
  blocked_by: { id: number; title: string; status: string; owner: Person | null }[]; hidden_blockers: number
  allowed_transitions: string[]
  submissions: { id: number; notes: string; evidence_reference: string; submitted_at: string }[]
  reviews: { id: number; decision: string; comments: string; reviewer: Person | null }[]
  due_date_history: { from_due_at: string | null; to_due_at: string; reason: string; revised_estimate_minutes: number; approved_by: number | null }[]
}
export type Dashboard = {
  banner: string; viewer: { email: string }; employee: Person & { role: string; department: string | null }
  tasks: TaskSummary[]; blockers: TaskSummary[]; pending_reviews: TaskSummary[]
  upcoming_deadlines: { task_id: number; title: string; due_at: string }[]
}
export type ProMe = { organization: { id: number; name: string }; role: string; department: string | null; permissions: string[] }
export type Project = { id: number; name: string; status: string; members?: { membership_id: number; name: string; project_role: string }[]; milestones?: { id: number; title: string; status: string; target_date: string | null }[] }

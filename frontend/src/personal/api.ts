import { api } from '../shared/api'

export type Task = { id: number; title: string; notes?: string; status: string; due_at: string | null; estimate_minutes: number | null; current_date: string; planned_date: string; priority: number; percent_complete: number }
export type Routine = { id: number; title: string; recurrence_rule: { freq: string; days?: number[]; interval?: number }; start_date: string; start_time: string | null; duration_minutes: number; flexibility: string }
export type Goal = { id: number; title: string; target_date: string | null; progress_percent: number }
export type Habit = { id: number; title: string; current_streak: number; completions_count: number }
export type Reminder = { id: number; reminder_type: string; title: string; schedule: { times: string[] }; enabled: boolean }
export type Block = { id: number; title: string; start_at: string; end_at: string; is_protected: boolean; is_fixed: boolean; object_type: string; object_id: number | null }
export type Conflict = { id: number; title: string; is_protected: boolean; is_fixed: boolean }
export type Schedule = { blocks: Block[]; routines: { routine_id: number; title: string; date: string; start_time: string | null; duration_minutes: number; status: string }[]; tasks: Task[]; reminders: Reminder[]; timezone: string }

export const P = {
  list: <T,>(kind: string) => api<T[]>(`/personal/${kind}/`),
  create: <T,>(kind: string, json: unknown) => api<T>(`/personal/${kind}/`, { method: 'POST', json }),
  remove: (kind: string, id: number) => api(`/personal/${kind}/${id}/`, { method: 'DELETE' }),
  patch: <T,>(kind: string, id: number, json: unknown) => api<T>(`/personal/${kind}/${id}/`, { method: 'PATCH', json }),
  taskStatus: (id: number, json: unknown) => api<Task>(`/personal/tasks/${id}/status/`, { method: 'POST', json }),
  schedule: (view: string, date: string) => api<Schedule>(`/personal/schedule/?view=${view}&date=${date}`),
}

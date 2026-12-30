import { Navigate, Outlet, Route, Routes } from 'react-router-dom'
import { PersonalNotifications } from '../personal/Notifications'
import { PersonalSuggestions } from '../personal/Suggestions'
import { PersonalConnections } from '../personal/Connections'
import { Onboarding } from '../personal/Onboarding'
import { Dashboard } from '../personal/Dashboard'
import { Focus } from '../personal/Focus'
import { GoalsHabits, Reflection, Reminders, Routines, Tasks } from '../personal/Lists'
import { ScheduleView } from '../personal/ScheduleView'
import { PersonalLayout } from '../personal/PersonalLayout'
import { ProfessionalApprovals } from '../professional/Approvals'
import { ProfessionalReports } from '../professional/Reports'
import { ProfessionalNotifications } from '../professional/Notifications'
import { ProfessionalSuggestions } from '../professional/Suggestions'
import { ProfessionalConnections } from '../professional/Connections'
import { ProfessionalHome } from '../professional/ProfessionalHome'
import { ProfessionalLayout } from '../professional/ProfessionalLayout'
import { AcceptInvite, Login, Register, VerifyEmail } from './AuthPages'
import { useAuth } from './auth'
import { NoOrgAccess, Selector } from './Selector'

function RequireAuth() {
  const { me, loading } = useAuth()
  if (loading) return <p className="p-8">Loading…</p>
  return me ? <Outlet /> : <Navigate to="/login" replace />
}

// Two separate route/layout trees. Server enforces access; routes are UX only.
export function Router() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/verify-email" element={<VerifyEmail />} />
      <Route element={<RequireAuth />}>
        <Route path="/" element={<Selector />} />
        <Route path="/accept-invite" element={<AcceptInvite />} />
        <Route path="/no-organization-access" element={<NoOrgAccess />} />
        <Route path="/personal/onboarding" element={<Onboarding />} />
        <Route path="/personal" element={<PersonalLayout />}><Route index element={<Dashboard />} /><Route path="calendar" element={<div className="rounded-2xl border border-slate-200/80 bg-white p-3 shadow-sm sm:p-5"><ScheduleView /></div>} /><Route path="tasks" element={<Tasks />} /><Route path="focus" element={<Focus />} /><Route path="routines" element={<Routines />} /><Route path="goals" element={<GoalsHabits />} /><Route path="reminders" element={<Reminders />} /><Route path="reflection" element={<Reflection />} /><Route path="connections" element={<PersonalConnections />} /><Route path="suggestions" element={<PersonalSuggestions />} /><Route path="notifications" element={<PersonalNotifications />} /></Route>
        <Route path="/professional" element={<ProfessionalLayout />}><Route index element={<ProfessionalHome />} /><Route path="connections" element={<ProfessionalConnections />} /><Route path="suggestions" element={<ProfessionalSuggestions />} /><Route path="notifications" element={<ProfessionalNotifications />} /><Route path="approvals" element={<ProfessionalApprovals />} /><Route path="reports" element={<ProfessionalReports />} /></Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

"""Professional-only reporting. Reads ONLY professional records (tasks, projects, organizations, scope).
It must never import personal, integrations or vector modules: a privacy test enforces this statically
and by inspecting the SQL it runs."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.professional_tasks.models import (
    DueDateHistory,
    ManagerReview,
    ProfessionalScheduleBlock,
    Task,
    TaskDependency,
    TaskStatusHistory,
    TaskSubmission,
    WorkAvailability,
)
from apps.projects.models import ProjectMember

WORKLOAD_STATUSES = ("assigned", "scheduled", "in_progress", "changes_requested", "blocked")
HORIZON_DAYS = 14
DISCLAIMER = ("These indicators are decision support, not a performance or disciplinary decision. "
              "Open the linked records, and correct any inaccurate data.")
DEFINITIONS = {
    "overdue": "Not completed and the due date has passed.",
    "open_effort_minutes": "Sum of estimates of open tasks (assigned, scheduled, in progress, changes requested, blocked).",
    "workload": f"Effort of open tasks due within {HORIZON_DAYS} days vs the person's stated availability over the same days. "
                "No stated availability means capacity is unknown and no warning is raised.",
    "adherence": "Planned work blocks that have ended, compared with when the task was actually completed.",
    "turnaround_hours": "Hours from the latest submission to the review decision.",
}


def _explain(*data_used, notes=()):
    return {"data_used": list(data_used), "definitions": DEFINITIONS,
            "notes": ["Counts are descriptive and are not a ranking of people. Complexity, priority, dependencies, "
                      "scope changes and external blockers all affect outcomes.", *notes]}


def _name(m):
    return m.user.full_name or m.user.email


def _counts(tasks) -> dict:
    out: dict = {}
    for t in tasks:
        out[t.status] = out.get(t.status, 0) + 1
    return out


def _overdue(tasks, now):
    return [t for t in tasks if t.due_at and t.due_at < now and t.status != "completed"]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", (s or "").casefold())).strip()


def _group(ids):
    return {"count": len(ids), "task_ids": sorted(ids)}


# ---------------- capacity ----------------
def _capacity_minutes(av: WorkAvailability | None, now: datetime) -> int | None:
    if av is None or not av.weekly_windows:
        return None
    tz = ZoneInfo(av.timezone)
    start = now.astimezone(tz).date()
    total = 0
    for i in range(HORIZON_DAYS):
        d = start + timedelta(days=i)
        day = 0
        for w in av.weekly_windows:
            if int(w["weekday"]) == d.weekday():
                h1, m1 = map(int, w["start"].split(":"))
                h2, m2 = map(int, w["end"].split(":"))
                day += max(0, (h2 * 60 + m2) - (h1 * 60 + m1))
        total += min(day, av.daily_limit_minutes) if av.daily_limit_minutes else day
    return total


def _open_load(tasks, now):
    horizon = now + timedelta(days=HORIZON_DAYS)
    return [t for t in tasks if t.status in WORKLOAD_STATUSES and (t.due_at is None or t.due_at <= horizon)]


def workload(tasks, now) -> dict:
    by_member: dict = {}
    for t in tasks:
        if t.assignee_id:
            by_member.setdefault(t.assignee_id, []).append(t)
    avail = {a.membership_id: a for a in WorkAvailability.objects.filter(membership_id__in=by_member)}
    rows = []
    for mid in sorted(by_member):
        ts = by_member[mid]
        load = _open_load(ts, now)
        effort = sum(t.estimate_minutes or 0 for t in load)
        cap = _capacity_minutes(avail.get(mid), now)
        rows.append({
            "membership_id": mid, "name": _name(ts[0].assignee), "effort_minutes": effort,
            "capacity_known": cap is not None, "capacity_minutes": cap,
            "concurrent_in_progress": sum(1 for t in ts if t.status == "in_progress"),
            "task_ids": sorted(t.id for t in load),
            "warning": "over_capacity" if cap is not None and effort > cap else None,
        })
    return {"horizon_days": HORIZON_DAYS, "members": rows}


def _full_effort(membership_id, now) -> int:
    """Number only (no content): a candidate's total open effort, used to avoid piling onto someone."""
    load = _open_load(list(Task.objects.filter(assignee_id=membership_id)), now)
    return sum(t.estimate_minutes or 0 for t in load)


# ---------------- team ----------------
def team_report(ctx, scope, now=None) -> dict:
    now = now or timezone.now()
    tasks = list(scope.visible_tasks().select_related("project", "assignee__user"))
    ids = {t.id for t in tasks}
    by_project = []
    for pid in sorted({t.project_id for t in tasks}):
        ts = [t for t in tasks if t.project_id == pid]
        by_project.append({"project_id": pid, "name": ts[0].project.name, "by_status": _counts(ts),
                           "overdue_count": len(_overdue(ts, now)), "task_ids": sorted(t.id for t in ts)})
    members = []
    for mid in sorted({t.assignee_id for t in tasks if t.assignee_id}):
        ts = [t for t in tasks if t.assignee_id == mid]
        members.append({
            "membership_id": mid, "name": _name(ts[0].assignee), "by_status": _counts(ts),
            "open_count": sum(1 for t in ts if t.status != "completed"),
            "open_effort_minutes": sum(t.estimate_minutes or 0 for t in ts if t.status in WORKLOAD_STATUSES),
            "blocked": sum(1 for t in ts if t.status == "blocked"),
            "postponed": sum(1 for t in ts if t.status == "postponed"),
            "overdue": len(_overdue(ts, now)),
        })
    return {
        "generated_at": now, "scope": "org" if scope.org_wide else "team",
        "totals": {"by_status": _counts(tasks), "overdue": _group([t.id for t in _overdue(tasks, now)])},
        "by_project": by_project, "members": members,
        "blockers": [{"task_id": t.id, "title": t.title, "reason": t.blocked_reason, "membership_id": t.assignee_id,
                      "assignee": _name(t.assignee) if t.assignee else None}
                     for t in tasks if t.status == "blocked"],
        "reviews": _reviews(tasks, ids),
        "workload": workload(tasks, now),
        "adherence": _adherence(ctx, tasks, ids, now),
        "explanation": _explain("Tasks in your reporting/department/project scope", "Task status history",
                                "Review and submission records", "Stated work availability",
                                "Planned professional schedule blocks"),
    }


def _reviews(tasks, ids) -> dict:
    awaiting = [t.id for t in tasks if t.status == "submitted_for_review"]
    changes = [t.id for t in tasks if t.status == "changes_requested"]
    hours = []
    for rv in ManagerReview.objects.filter(task_id__in=ids):
        sub = (TaskSubmission.objects.filter(task_id=rv.task_id, submitted_at__lte=rv.reviewed_at)
               .order_by("-submitted_at").first())
        if sub:
            hours.append((rv.reviewed_at - sub.submitted_at).total_seconds() / 3600)
    return {"awaiting_review": _group(awaiting), "changes_requested": _group(changes),
            "turnaround_hours": {"sample_size": len(hours),
                                 "average": round(sum(hours) / len(hours), 1) if hours else None}}


def _adherence(ctx, tasks, ids, now) -> dict:
    by_id = {t.id: t for t in tasks}
    blocks = ProfessionalScheduleBlock.objects.filter(
        organization_id=ctx.organization_id, task_id__in=ids, end_at__lt=now)
    done_at = {}
    for h in TaskStatusHistory.objects.filter(task_id__in=ids, to_status="completed").order_by("changed_at"):
        done_at[h.task_id] = h.changed_at  # latest completion wins
    on_time, late, notdone = [], [], []
    for b in blocks:
        t = by_id[b.task_id]
        c = done_at.get(t.id)
        if t.status == "completed" and c is not None:
            (on_time if c <= b.end_at else late).append(t.id)
        else:
            notdone.append(t)
    ctxs = []
    for t in notdone:
        why = t.blocked_reason or ""
        if t.status == "postponed":
            last = DueDateHistory.objects.filter(task=t).order_by("-id").first()
            why = last.reason if last else "postponed"
        ctxs.append({"task_id": t.id, "status": t.status, "reason": why})
    return {"completed_by_block_end": _group(set(on_time)), "completed_late": _group(set(late)),
            "not_completed": {**_group({t.id for t in notdone}), "context": ctxs}}


# ---------------- project ----------------
def _project_data(scope, project, now) -> dict:
    all_count = Task.objects.filter(project=project).count()
    tasks = list(scope.visible_tasks().filter(project=project).select_related("assignee__user", "milestone"))
    ids = {t.id for t in tasks}
    risks = []
    for t in tasks:
        if t.status == "completed":
            continue
        reasons, vis, hidden = set(), [], 0
        for dep in TaskDependency.objects.filter(task=t).select_related("depends_on"):
            pre = dep.depends_on
            if pre.status == "completed":
                continue
            if pre.id not in ids:
                hidden += 1
                continue
            vis.append(pre.id)
            if pre.status == "blocked":
                reasons.add("prerequisite_blocked")
            if pre.due_at and pre.due_at < now:
                reasons.add("prerequisite_overdue")
            if pre.status in ("backlog", "assigned") and not ProfessionalScheduleBlock.objects.filter(task=pre).exists():
                reasons.add("prerequisite_unscheduled")
            if pre.due_at and t.due_at and pre.due_at > t.due_at:
                reasons.add("prerequisite_due_after_dependent")
        if reasons or hidden:
            risks.append({"task_id": t.id, "title": t.title, "reasons": sorted(reasons),
                          "prerequisite_task_ids": sorted(vis), "hidden_prerequisites": hidden})
    risk_ids = {r["task_id"] for r in risks if r["reasons"]}
    miles = []
    for ms in project.milestones.all().order_by("id"):
        ts = [t for t in tasks if t.milestone_id == ms.id]
        opn = [t for t in ts if t.status != "completed"]
        reasons = []
        if ms.target_date and ms.target_date < now.date() and opn:
            reasons.append("target_date_passed_with_open_tasks")
        if any(t.id in risk_ids for t in opn):
            reasons.append("open_task_with_dependency_risk")
        if ms.target_date and any(t.due_at and t.due_at.date() > ms.target_date for t in opn):
            reasons.append("open_task_due_after_target")
        miles.append({"milestone_id": ms.id, "title": ms.title, "target_date": ms.target_date, "status": ms.status,
                      "open_count": len(opn), "task_ids": sorted(t.id for t in ts),
                      "at_risk": bool(reasons), "reasons": reasons})
    crit = [t for t in tasks if t.acceptance_criteria.strip()]
    horizon = now + timedelta(days=HORIZON_DAYS)
    return {
        "project": {"id": project.id, "name": project.name, "status": project.status},
        "task_ids": sorted(ids), "by_status": _counts(tasks),
        "coverage": {"visible_task_count": len(tasks), "hidden_task_count": all_count - len(tasks)},
        "dependency_risks": risks, "milestones": miles,
        "acceptance": {"total": len(crit), "completed": sum(1 for t in crit if t.status == "completed")},
        "open_blockers": [{"task_id": t.id, "title": t.title, "reason": t.blocked_reason}
                          for t in tasks if t.status == "blocked"],
        "upcoming_deadlines": [{"task_id": t.id, "title": t.title, "due_at": t.due_at}
                               for t in sorted(tasks, key=lambda x: (x.due_at or now, x.id))
                               if t.status != "completed" and t.due_at and now <= t.due_at <= horizon],
    }


def project_report(ctx, scope, project, now=None) -> dict:
    now = now or timezone.now()
    return {**_project_data(scope, project, now), "generated_at": now,
            "explanation": _explain("Tasks of this project that are within your scope", "Task dependencies",
                                    "Milestones", notes=["Tasks outside your scope are counted but never shown."])}


# ---------------- member ----------------
def member_report(ctx, scope, m, now=None) -> dict:
    now = now or timezone.now()
    tasks = list(scope.visible_tasks().filter(assignee=m).select_related("project"))
    ids = [t.id for t in tasks]
    horizon = now + timedelta(days=HORIZON_DAYS)
    own = m.id == ctx.membership_id
    return {
        "banner": "Your professional report" if own else f"Viewing professional workspace for {_name(m)}",
        "employee": {"membership_id": m.id, "name": _name(m), "role": m.role.key,
                     "department": m.department.name if m.department else None},
        "counts": {"by_status": _counts(tasks), "overdue": _group([t.id for t in _overdue(tasks, now)])},
        "tasks": [{"task_id": t.id, "title": t.title, "status": t.status, "due_at": t.due_at,
                   "project": t.project.name} for t in tasks],
        "submissions": [{"task_id": s.task_id, "submitted_at": s.submitted_at, "evidence_type": s.evidence_type,
                         "notes": s.notes} for s in TaskSubmission.objects.filter(
                             task_id__in=ids, submitted_by=m).order_by("-submitted_at")[:10]],
        "postponements": [{"task_id": h.task_id, "from_due_at": h.from_due_at, "to_due_at": h.to_due_at,
                           "reason": h.reason, "approved": h.approved_by_id is not None}
                          for h in DueDateHistory.objects.filter(task_id__in=ids).order_by("-id")[:20]],
        "upcoming": [{"task_id": t.id, "title": t.title, "due_at": t.due_at} for t in tasks
                     if t.status != "completed" and t.due_at and now <= t.due_at <= horizon],
        "reviews": ManagerReview.objects.filter(task_id__in=ids).count(),
        "generated_at": now,
        "explanation": _explain("This person's professional tasks within your scope", "Submissions and postponement history"),
    }


# ---------------- insights ----------------
def insights(ctx, scope, now=None) -> dict:
    now = now or timezone.now()
    tasks = list(scope.visible_tasks().select_related("project", "assignee__user"))
    observed, suggestions = [], []
    groups: dict = {}
    for t in tasks:
        if t.status == "blocked" and t.blocked_reason.strip():
            groups.setdefault(_norm(t.blocked_reason), []).append(t)
    for ts in groups.values():
        if len(ts) >= 2:
            observed.append({"kind": "observed", "type": "recurring_blocker", "reason": ts[0].blocked_reason,
                             "count": len(ts), "source_task_ids": sorted(t.id for t in ts)})
    wl = workload(tasks, now)
    over = [m for m in wl["members"] if m["warning"]]
    for m in over:
        observed.append({"kind": "observed", "type": "overload", "membership_id": m["membership_id"],
                         "name": m["name"], "effort_minutes": m["effort_minutes"],
                         "capacity_minutes": m["capacity_minutes"], "source_task_ids": m["task_ids"]})
    for p in scope.visible_projects():
        for ms in _project_data(scope, p, now)["milestones"]:
            if ms["at_risk"]:
                observed.append({"kind": "observed", "type": "milestone_risk", "project_id": p.id,
                                 "milestone_id": ms["milestone_id"], "reasons": ms["reasons"],
                                 "source_task_ids": ms["task_ids"] or [0]})
    for t in tasks:
        if t.status == "postponed":
            hist = DueDateHistory.objects.filter(task=t).order_by("id")
            observed.append({"kind": "observed", "type": "postponement", "title": t.title,
                             "reasons": [h.reason for h in hist], "source_task_ids": [t.id]})
    suggestions = _redistribute(scope, tasks, over, now)
    return {"generated_at": now, "observed": observed, "suggestions": suggestions,
            "interpretation": _interpret(observed, suggestions), "disclaimer": DISCLAIMER,
            "explanation": _explain("Tasks in your scope", "Recorded blocker and postponement reasons",
                                    "Stated availability")}


def _redistribute(scope, tasks, over, now):
    out = []
    for o in sorted(over, key=lambda m: -m["effort_minutes"]):
        effort = o["effort_minutes"]
        movable = sorted((t for t in tasks if t.assignee_id == o["membership_id"] and t.status in ("assigned", "scheduled")
                          and t.id in o["task_ids"]), key=lambda t: -(t.estimate_minutes or 0))
        for t in movable:
            if effort <= o["capacity_minutes"]:
                break
            est = t.estimate_minutes or 0
            best = None
            for pm in ProjectMember.objects.filter(project=t.project).exclude(membership_id=o["membership_id"]
                                                                              ).select_related("membership"):
                m = pm.membership
                if m.status != "active" or not scope.can_assign(t.project, m.id):
                    continue
                cap = _capacity_minutes(WorkAvailability.objects.filter(membership=m).first(), now)
                load = _full_effort(m.id, now)
                if cap is not None and load + est <= cap and (best is None or load < best[0]):
                    best = (load, m)
            if best:
                effort -= est
                out.append({"kind": "suggestion", "type": "redistribute", "task_id": t.id,
                            "from_membership_id": o["membership_id"], "to_membership_id": best[1].id,
                            "reason": f"{o['name']} is over stated capacity; {_name(best[1])} has room.",
                            "requires_manager_review": True})
    return out


def _interpret(observed, suggestions):
    from apps.intelligence.providers import ai_enabled, get_provider
    from apps.intelligence.schemas import BRIEFING_SCHEMA, BriefingOutput

    if not (ai_enabled() and (observed or suggestions)):
        return None
    import json

    facts = json.dumps({"observed": observed, "suggestions": suggestions}, default=str)
    try:
        p = get_provider()
        res = p.generate_structured(
            "Explain these work facts to a manager in 2-3 sentences. Use ONLY the facts given; do not rank or "
            "judge people; do not invent causes. Output JSON matching the schema.", facts, BRIEFING_SCHEMA)
        return {"kind": "interpretation", "text": BriefingOutput.model_validate(res["data"]).summary,
                "model": p.model, "based_on": "the observed facts above"}
    except Exception:  # noqa: BLE001 - interpretation is optional
        return None


# ---------------- weekly ----------------
def weekly(ctx, scope, now=None) -> dict:
    now = now or timezone.now()
    team = bool(scope.visible_member_ids())
    qs = scope.visible_tasks() if team else scope.visible_tasks().filter(assignee_id=ctx.membership_id)
    tasks = list(qs)
    ids = [t.id for t in tasks]
    done = set(TaskStatusHistory.objects.filter(
        task_id__in=ids, to_status="completed", changed_at__gte=now - timedelta(days=7)).values_list("task_id", flat=True))
    return {
        "generated_at": now, "scope": "team" if team else "own",
        "completed_last_7_days": _group(done),
        "blocked_now": _group([t.id for t in tasks if t.status == "blocked"]),
        "overdue_now": _group([t.id for t in _overdue(tasks, now)]),
        "due_next_7_days": _group([t.id for t in tasks if t.status != "completed" and t.due_at
                                   and now <= t.due_at <= now + timedelta(days=7)]),
        "explanation": _explain("Task status history and due dates within your scope"),
    }


def weekly_text(s: dict) -> str:
    return (f"{s['completed_last_7_days']['count']} completed in the last 7 days. "
            f"Now: {s['blocked_now']['count']} blocked, {s['overdue_now']['count']} overdue. "
            f"Next 7 days: {s['due_next_7_days']['count']} due. ({s['scope']} view)")


__all__ = ["team_report", "project_report", "member_report", "insights", "weekly", "weekly_text"]

"""Daily briefing: facts come only from the caller's workspace; the LLM only phrases those facts."""

import json
import logging
from zoneinfo import ZoneInfo

from django.utils import timezone
from pydantic import ValidationError

from apps.integrations.repositories import items_for

from .models import ActionProposal
from .providers import ai_enabled, get_provider
from .schemas import BRIEFING_SCHEMA, BriefingOutput

log = logging.getLogger(__name__)
SYSTEM = ("Write a short, friendly daily briefing using ONLY the JSON facts provided. Do not invent items. "
          "Output JSON matching the schema.")


def build_facts(ctx) -> dict:
    now = timezone.now()
    if ctx.workspace_type.value == "personal":
        from apps.personal.models import PersonalTask, PersonalWorkspace
        from apps.personal.services import today_in

        ws = PersonalWorkspace.objects.get(id=ctx.workspace_id, owner_user_id=ctx.owner_user_id)
        today, tz = today_in(ws), ZoneInfo(ws.timezone)
        tasks = [{"title": t.title, "due_at": t.due_at.isoformat() if t.due_at else None}
                 for t in PersonalTask.objects.filter(workspace=ws, current_date__lte=today).exclude(
                     status__in=("complete", "skipped")).order_by("priority", "id")[:15]]
        props = ActionProposal.objects.filter(workspace_type="personal", workspace_id=ws.id,
                                              owner_user_id=ctx.owner_user_id, approval_state="pending").count()
    else:
        from apps.professional_tasks.models import Task

        today, tz = now.date(), ZoneInfo("UTC")
        tasks = [{"title": t.title, "due_at": t.due_at.isoformat() if t.due_at else None}
                 for t in Task.objects.filter(organization_id=ctx.organization_id, assignee_id=ctx.membership_id
                                              ).exclude(status="completed").order_by("due_at", "id")[:15]]
        props = ActionProposal.objects.filter(workspace_type="professional", workspace_id=ctx.workspace_id,
                                              membership_id=ctx.membership_id, approval_state="pending").count()
    events = [{"title": i.title, "start_at": i.start_at.isoformat()}
              for i in items_for(ctx).filter(source_type="calendar_event", status="active", start_at__isnull=False)
              if i.start_at.astimezone(tz).date() == today]
    return {"date": today.isoformat(), "tasks": tasks, "events": events, "pending_proposals": props}


def rules_summary(f: dict) -> str:
    bits = [f"{len(f['tasks'])} open task(s)", f"{len(f['events'])} event(s) today"]
    if f["pending_proposals"]:
        bits.append(f"{f['pending_proposals']} AI suggestion(s) waiting for review")
    return f"For {f['date']}: " + ", ".join(bits) + "."


def make_briefing(ctx) -> dict:
    facts = build_facts(ctx)
    summary, by = rules_summary(facts), "rules"
    if ai_enabled() and (facts["tasks"] or facts["events"]):
        try:
            res = get_provider().generate_structured(SYSTEM, json.dumps(facts), BRIEFING_SCHEMA)
            summary, by = BriefingOutput.model_validate(res["data"]).summary, "ai"
        except (ValidationError, Exception):  # noqa: BLE001 - never fail the page because of the model
            log.warning("briefing fell back to rules")
    return {"facts": facts, "summary": summary, "generated_by": by}

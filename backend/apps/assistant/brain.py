"""Orchestrates one chat turn. Order: deterministic command -> data question -> grounded document answer
-> honest "I don't know". Nothing here asks a model to invent facts."""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings

from apps.personal import services as pservices
from apps.personal.models import PersonalTask, PersonalWorkspace, Routine, RoutineOccurrence
from apps.personal.recurrence import occurrences

from . import actions, docs, parser, retrieval
from .models import docs_for

HELP = "I can add or change tasks and routines, open pages, and answer from your documents. Try a suggestion below."
NOT_FOUND = "Sorry, that's not available."
NOT_AVAILABLE = "Sorry, that's not available."


GENERIC = set("""inside contain contains content contents summary summarize summarise summarized overview about
document documents doc docs pdf file files upload uploaded uploaded read describe explain say says mention
mentioned main points point gist brief details detail""".split())


def _overview(ctx, text: str) -> dict | None:
    """Generic questions ("what is inside it?", "summarize my pdf") have no keywords to match, so show the
    opening of the most relevant document (the one named, else the newest). Verbatim text only."""
    from .models import DocumentChunk

    docs_qs = list(docs_for(ctx).order_by("-id")[:20])
    if not docs_qs:
        return None
    low = text.lower()
    named = [d for d in docs_qs if d.name.lower().rsplit(".", 1)[0] in low]
    doc = (named or docs_qs)[0]
    chunks = list(DocumentChunk.objects.filter(document=doc).order_by("idx")[:3])
    if not chunks:
        return None
    body = " ".join(c.text for c in chunks).strip()
    quote = body[:600].rsplit(" ", 1)[0] + ("…" if len(body) > 600 else "")
    answer = None
    if getattr(settings, "AI_ENABLED", False):
        try:
            from .grounded import grounded_answer

            answer = grounded_answer(text, [{"document": doc.name, "quote": quote, "text": body[:2500]}])
        except Exception:  # noqa: BLE001
            answer = None
    more = f" ({len(docs_qs)} documents uploaded; ask about one by name.)" if len(docs_qs) > 1 and not named else ""
    return {"text": answer or f"“{doc.name}” starts with: {quote}{more}",
            "meta": {"citations": [{"document": doc.name, "quote": quote}], "grounded": "model" if answer else "quote"}}


def _doc_answer(ctx, text: str) -> dict:
    from .retrieval import tokens

    words = set(tokens(text))
    if not words or words <= GENERIC:
        if (o := _overview(ctx, text)) is not None:
            return o
    hits = retrieval.search(ctx, text)
    if not hits:
        return _overview(ctx, text) if words & GENERIC else {"text": NOT_FOUND, "meta": {}}
    answer = None
    if getattr(settings, "AI_ENABLED", False):
        try:
            from .grounded import grounded_answer

            answer = grounded_answer(text, hits)
        except Exception:  # noqa: BLE001 - any model failure falls back to the verbatim quote
            answer = None
    cites = [{"document": h["document"], "quote": h["quote"]} for h in hits[:3] if h["quote"]]
    if answer:
        return {"text": answer, "meta": {"citations": cites, "grounded": "model"}}
    top = hits[0]
    return {"text": f"From “{top['document']}”: {top['quote']}", "meta": {"citations": cites, "grounded": "quote"}}


def _list_today(ctx) -> dict:
    if ctx.workspace_type.value == "personal":
        ws = PersonalWorkspace.objects.get(id=ctx.workspace_id, owner_user_id=ctx.owner_user_id)
        today = pservices.today_in(ws)
        tasks = PersonalTask.objects.filter(workspace=ws, current_date=today).exclude(status="complete")
        lines = [f"• {t.title} ({t.status})" for t in tasks[:15]]
        for r in Routine.objects.filter(workspace=ws, active=True):
            if today in occurrences(r.recurrence_rule, r.start_date, r.end_date, today, today):
                done = RoutineOccurrence.objects.filter(routine=r, date=today, status="complete").exists()
                lines.append(f"• routine: {r.title}{' (done)' if done else ''}")
        if not lines:
            return {"text": f"Nothing is scheduled for today ({today}).", "meta": {}}
        first = tasks.first()
        return {"text": f"Today ({today}):\n" + "\n".join(lines), "meta": {"focus": {"obj": "task", "title": first.title} if first else {}}}
    from apps.access_control.scope import scope_for

    qs = scope_for(ctx).visible_tasks().filter(assignee_id=ctx.membership_id).exclude(status__in=["completed", "cancelled"])
    lines = [f"• {t.title} ({t.status})" for t in qs.order_by("due_at")[:15]]
    return {"text": "Your open assigned tasks:\n" + "\n".join(lines) if lines else "You have no open assigned tasks.", "meta": {}}


def _progress(ctx) -> dict:
    if ctx.workspace_type.value != "personal":
        from apps.access_control.scope import scope_for

        qs = scope_for(ctx).visible_tasks().filter(assignee_id=ctx.membership_id)
        total, done = qs.count(), qs.filter(status="completed").count()
        return {"text": f"You have completed {done} of {total} assigned tasks.", "meta": {}}
    ws = PersonalWorkspace.objects.get(id=ctx.workspace_id, owner_user_id=ctx.owner_user_id)
    today = pservices.today_in(ws)
    week = PersonalTask.objects.filter(workspace=ws, current_date__gte=today - timedelta(days=6), current_date__lte=today)
    n, d = week.count(), week.filter(status="complete").count()
    return {"text": f"Last 7 days: {d} of {n} tasks completed ({round(100 * d / n) if n else 0}%).", "meta": {}}


def _doc_tasks(ctx, hint: str) -> dict:
    ds = docs_for(ctx)
    if hint:
        named = [d for d in ds if hint.lower() in d.name.lower()]
        ds = named or ds
    out, used = [], None
    for d in ds.order_by("-id")[:5]:
        text = "\n".join(c.text for c in d.chunks.all())
        cands = docs.task_candidates(text)
        if cands:
            out, used = cands, d
            break
    if used is None:
        return {"text": "I found no tasks in your documents. I only extract lines the document itself marks, like “- [ ] item”, “TODO: item”, “Task: item” or “Action: item”.", "meta": {}}
    meta = {"candidates": {"document": used.name, "items": out, "accepted": []}}
    if ctx.workspace_type.value != "personal":
        return {"text": f"“{used.name}” lists {len(out)} task(s): " + "; ".join(c["title"] for c in out[:8]) +
                ". Add them from the Tasks page; the assistant only creates tasks in Personal.", "meta": {"citations": [{"document": used.name, "quote": c["quote"]} for c in out[:3]]}}
    return {"text": f"Found {len(out)} task(s) marked in “{used.name}”. Pick the ones to add:", "meta": meta}


def _existing(ctx, k: str, p: dict, text: str) -> dict:
    if ctx.workspace_type.value != "personal":
        return {"text": "I change tasks and routines only in your Personal workspace.", "meta": {}}
    obj, name = p["obj"], p["name"]
    try:
        found = actions.find(ctx, "task" if obj == "any" else obj, name)
        if not found and obj == "any":
            obj = "routine"
            found = actions.find(ctx, "routine", name)
        elif obj == "any":
            obj = "task"
    except actions.ActionError as e:
        return {"text": str(e), "meta": {}}
    if not found:
        return {"text": f"Sorry, I couldn't find “{name}” in your tasks or routines." if p["obj"] == "any" else f"Sorry, I couldn't find that {obj}.", "meta": {}}
    exact = [x for x in found if x.title.lower() == name.lower()]
    if len(exact) != 1 and len(found) > 1:
        names = "; ".join(f"“{x.title}”" for x in found)
        return {"text": f"More than one {obj} matches: {names}. Say the full name so I change the right one.", "meta": {}}
    item = exact[0] if exact else found[0]
    note = f"Changed by the chatbot from your message: “{text[:300]}”"
    try:
        if k == "delete_item":
            return {"text": f"Delete {obj} “{item.title}”? This cannot be undone. Reply “yes” to confirm or “no” to cancel.",
                    "meta": {"pending": {"kind": "confirm_delete", "obj": obj, "id": item.id}, "suggestions": ["yes", "no"]}}
        if k == "complete_item":
            card = actions.complete(ctx, obj, item)
            return {"text": f"Marked {obj} “{card['title']}” as done.", "meta": {"cards": [card]}}
        card = (actions.update_task if obj == "task" else actions.update_routine)(ctx, item, p["changes"], note=note)
        return {"text": f"Updated {obj} “{card['title']}”.", "meta": {"cards": [card]}}
    except actions.ActionError as e:
        return {"text": str(e), "meta": {}}


def _reply(ctx, text: str, pending: dict | None = None) -> dict:
    """Returns {"text", "meta"} for one user message. `pending` = a clarifying question we asked last turn."""
    kind = ctx.workspace_type.value
    today = (pservices.today_in(PersonalWorkspace.objects.get(id=ctx.workspace_id, owner_user_id=ctx.owner_user_id))
             if kind == "personal" else None)
    from datetime import date

    today = today or date.today()

    if pending and pending.get("kind") == "confirm_delete":
        ans = text.strip().lower().rstrip(".! ")
        if ans in ("yes", "y", "yep", "confirm", "ok", "okay", "delete", "delete it", "yes delete it"):
            try:
                card = actions.delete(ctx, pending["obj"], int(pending["id"]))
            except actions.ActionError as e:
                return {"text": str(e), "meta": {}}
            if card is None:
                return {"text": "That item no longer exists.", "meta": {}}
            return {"text": f"Deleted {pending['obj']} “{card['title']}”.", "meta": {"cards": [card]}}
        if ans in ("no", "n", "cancel", "nope", "stop", "dont", "don't"):
            return {"text": "Okay, I kept it.", "meta": {}}
    if pending and pending.get("kind") == "create_routine":
        rule, _ = parser._freq(" " + text)
        if rule:
            text = f"create routine {pending['title']} {text}"
    intent = parser.parse(text, today, kind)
    if intent is None:
        from .intent_llm import classify

        intent = classify(text, today, kind)  # optional; None when AI is off or unsure

    if intent is None:
        if docs_for(ctx).exists():
            return _doc_answer(ctx, text)
        return {"text": NOT_AVAILABLE, "meta": {}}
    k, p = intent.kind, intent.params
    if k == "help":
        return {"text": HELP, "meta": {}}
    if k == "clarify":
        return {"text": p["ask"], "meta": {"pending": p.get("pending")} if p.get("pending") else {}}
    if k == "navigate":
        label = parser.LABELS.get(p["path"], "page")
        return {"text": f"Opening {label}.", "meta": {"navigate": p["path"]}}
    if k == "open_documents":
        return {"text": "Opening your documents.", "meta": {"panel": "documents"}}
    if k in ("create_task", "create_routine"):
        if kind != "personal":
            return {"text": "I create tasks and routines only in your Personal workspace. In Professional, use the Tasks page or AI suggestions.", "meta": {}}
        note = f"Created by the chatbot from your message: “{text[:300]}”"
        try:
            card = (actions.create_task if k == "create_task" else actions.create_routine)(ctx, p, note=note)
        except actions.ActionError as e:
            return {"text": str(e), "meta": {}}
        what = "task" if k == "create_task" else "routine"
        return {"text": f"Created {what} “{card['title']}”.", "meta": {"cards": [card]}}
    if k in ("delete_item", "complete_item", "edit_item"):
        return _existing(ctx, k, p, text)
    if k == "plan_day":
        if kind != "personal":
            return {"text": "Sorry, planning is only in your Personal workspace.", "meta": {}}
        from zoneinfo import ZoneInfo

        ws = PersonalWorkspace.objects.get(id=ctx.workspace_id, owner_user_id=ctx.owner_user_id)
        res = pservices.plan_day(ws, ctx.actor_user_id)
        tz = ZoneInfo(ws.timezone)
        if not res["planned"] and not res["unplaced"]:
            return {"text": "Nothing to plan. Everything open is already scheduled.", "meta": {}}
        lines = [f"• {p['title']} at {p['start'].astimezone(tz):%H:%M}" for p in res["planned"][:8]]
        txt = f"Planned {len(res['planned'])} task(s):\n" + "\n".join(lines) if lines else "I could not fit any task."
        if res["unplaced"]:
            txt += f"\n{len(res['unplaced'])} did not fit in your free time."
        return {"text": txt, "meta": {"suggestions": ["open calendar", "what's due today?"]}}
    if k == "list_today":
        return _list_today(ctx)
    if k == "progress":
        return _progress(ctx)
    if k == "doc_tasks":
        return _doc_tasks(ctx, p.get("hint", ""))
    return {"text": HELP, "meta": {}}


def _short(title: str) -> str | None:
    """Only offer a chip that names an item when the name is short and plain enough to be matched back."""
    t = (title or "").strip()
    return t if 2 <= len(t) <= 40 and not any(c in t for c in "“”\"\n") else None


def _follow_ups(ctx, out: dict) -> list[str]:
    """Next things worth asking, each one a message the assistant really understands, built from what just happened."""
    meta, personal = out["meta"], ctx.workspace_type.value == "personal"
    if meta.get("pending") or meta.get("candidates"):
        return []
    if not personal:
        if meta.get("citations"):
            return ["open documents", "my progress"]
        return ["what's due today?", "my progress", "open reports"]
    cards = meta.get("cards") or []
    c = cards[0] if cards else None
    name = _short(c["title"]) if c else _short((meta.get("focus") or {}).get("title"))
    if c:
        obj = c["type"].split("_")[0]
        kind = c["type"].split("_")[1]
        if kind == "deleted":
            return ["what's due today?", f"open {obj}s", "open calendar"]
        if kind == "completed":
            return ["what's due today?", "my progress", "open calendar"]
        out_ = []
        if name:
            out_.append(f"mark {obj} {name} done")
            out_.append(f"reschedule task {name} to tomorrow" if obj == "task" else f"change routine {name} to weekdays")
        out_ += ["what's due today?", "open calendar"]
        return out_[:4]
    if meta.get("citations"):
        return ["create tasks from my document", "open documents"]
    if name:
        return [f"mark task {name} done", "my progress", "open calendar"]
    if meta.get("navigate") or meta.get("panel"):
        return ["what's due today?", "my progress"]
    return ["plan my day", "what's due today?", "my progress", "open calendar"]


def reply(ctx, text: str, pending: dict | None = None) -> dict:
    out = _reply(ctx, text, pending)
    if not out["meta"].get("suggestions"):
        fu = _follow_ups(ctx, out)
        if fu:
            out["meta"] = {**out["meta"], "suggestions": fu}
    return out

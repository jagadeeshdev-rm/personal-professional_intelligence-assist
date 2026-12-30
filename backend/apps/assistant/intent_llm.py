"""Optional model-based intent reader for messages the fixed parser did not recognise.
The model only picks one allowlisted intent and fills fields; it never answers, never touches data.
Every field is validated here, and the result goes through the same executors (and delete confirmation)
as typed commands. Any failure or doubt => None => the polite "not available" reply."""

from __future__ import annotations

import re
from datetime import date

from apps.intelligence.providers import ai_enabled, get_provider

from .parser import NAV_PERSONAL, NAV_PROFESSIONAL, Intent

INTENTS = ["create_task", "create_routine", "edit_item", "delete_item", "complete_item", "list_today", "progress", "navigate", "none"]
SCHEMA = {"type": "OBJECT", "properties": {
    "intent": {"type": "STRING", "enum": INTENTS},
    "title": {"type": "STRING"}, "obj": {"type": "STRING", "enum": ["task", "routine", "any"]},
    "name": {"type": "STRING"}, "new_title": {"type": "STRING"},
    "date": {"type": "STRING"}, "time": {"type": "STRING"},
    "freq": {"type": "STRING", "enum": ["", "daily", "weekdays", "weekly"]},
    "duration": {"type": "INTEGER"}, "priority": {"type": "INTEGER"},
    "page": {"type": "STRING"}}, "required": ["intent"]}
SYSTEM = (
    "You classify one message sent to a personal task assistant. Choose exactly one intent from the allowed list. "
    "create_task: user wants a to-do or reminder added (title; optional date YYYY-MM-DD, time HH:MM 24h, priority 1-5). "
    "create_routine: a repeating habit (title, freq daily|weekdays|weekly, optional time, duration minutes). "
    "edit_item: change an existing task/routine (obj, name = its current title, and new_title and/or date/time/freq). "
    "delete_item / complete_item: name = existing title. list_today: what is due today. progress: how much is done. "
    "navigate: open an app page (page = one of the allowed page words). "
    "Use none for anything else: general knowledge, chit-chat, questions about documents, or if unsure. Never invent titles; "
    "copy words the user wrote. Resolve relative dates using the given today's date.")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _s(v, n=300) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def classify(text: str, today: date, workspace: str) -> Intent | None:
    if not ai_enabled():
        return None
    table = NAV_PERSONAL if workspace == "personal" else NAV_PROFESSIONAL
    pages = sorted({w for words in table.values() for w in words})
    try:
        out = get_provider().generate_structured(
            SYSTEM, f"Today is {today.isoformat()} ({today:%A}). Allowed pages: {', '.join(pages)}.\nMessage: {text[:500]}", SCHEMA)["data"]
    except Exception:  # noqa: BLE001 - model down/invalid => behave as if not understood
        return None
    k = out.get("intent")
    if k not in INTENTS or k == "none":
        return None
    d = _s(out.get("date"), 10)
    try:
        d = date.fromisoformat(d).isoformat() if d else None
    except ValueError:
        d = None
    tm = _s(out.get("time"), 5)
    tm = tm if _TIME.match(tm) else None
    freq = out.get("freq") or ""
    pr = out.get("priority") if isinstance(out.get("priority"), int) and 1 <= out["priority"] <= 5 else None
    dur = out.get("duration") if isinstance(out.get("duration"), int) and 5 <= out["duration"] <= 600 else None
    title, name, obj = _s(out.get("title")), _s(out.get("name")), out.get("obj") if out.get("obj") in ("task", "routine", "any") else "any"
    # the model may not invent text: every title/name must come from the user's own message
    low = text.lower()
    if title and title.lower() not in low:
        return None
    if name and name.lower() not in low:
        return None
    if k == "create_task" and title:
        return Intent("create_task", {"title": title, "date": d, "time": tm, "estimate": dur, "priority": pr or 3})
    if k == "create_routine" and title and freq:
        return Intent("create_routine", {"title": title, "rule": {"freq": freq}, "start_time": tm, "duration": dur or 30})
    if k in ("delete_item", "complete_item") and name:
        return Intent(k, {"obj": obj, "name": name})
    if k == "edit_item" and name:
        ch: dict = {}
        nt = _s(out.get("new_title"))
        if nt and nt.lower() in low:
            ch["title"] = nt
        if d:
            ch["date"] = d
        if tm:
            ch["time" if obj != "routine" else "start_time"] = tm
        if freq and obj == "routine":
            ch["rule"] = {"freq": freq}
        if pr and obj != "routine":
            ch["priority"] = pr
        return Intent("edit_item", {"obj": obj, "name": name, "changes": ch}) if ch else None
    if k == "list_today":
        return Intent("list_today")
    if k == "progress":
        return Intent("progress")
    if k == "navigate":
        word = _s(out.get("page"), 40).lower()
        for path, words in table.items():
            if word in words:
                return Intent("navigate", {"path": path})
    return None

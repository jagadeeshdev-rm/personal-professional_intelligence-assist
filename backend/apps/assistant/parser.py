"""Deterministic command parser. Understands a small, fixed set of commands. It never guesses:
anything it does not clearly understand returns None (or asks a clarifying question)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, time, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
ABBR = {d[:3]: i for i, d in enumerate(WEEKDAYS)}

NAV_PERSONAL = {
    "/personal": ["dashboard", "home", "overview"],
    "/personal/calendar": ["calendar", "schedule"],
    "/personal/tasks": ["tasks", "task list", "to do", "todo"],
    "/personal/routines": ["routines", "routine"],
    "/personal/goals": ["goals", "habits"],
    "/personal/reminders": ["reminders", "reminder"],
    "/personal/reflection": ["reflection", "journal", "diary"],
    "/personal/suggestions": ["ai suggestions", "suggestions", "proposals"],
    "/personal/notifications": ["notifications", "alerts"],
    "/personal/connections": ["connections", "integrations", "gmail", "google calendar", "outlook"],
}
NAV_PROFESSIONAL = {
    "/professional": ["dashboard", "home", "overview", "tasks", "projects", "team"],
    "/professional/reports": ["reports", "report", "insights"],
    "/professional/approvals": ["approvals", "approval"],
    "/professional/notifications": ["notifications", "alerts"],
    "/professional/suggestions": ["ai suggestions", "suggestions", "proposals"],
    "/professional/connections": ["connections", "integrations", "gmail", "google calendar", "outlook"],
}
LABELS = {p: p.rsplit("/", 1)[-1].replace("personal", "dashboard").replace("professional", "dashboard").title()
          for p in [*NAV_PERSONAL, *NAV_PROFESSIONAL]}


@dataclass
class Intent:
    kind: str
    params: dict = field(default_factory=dict)


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t.strip())


def parse_when(text: str, today: date) -> tuple[date | None, time | None, str]:
    """Pull a date and a time out of free text. Returns (date, time, text-with-those-removed)."""
    d: date | None = None
    t: time | None = None
    s = " " + text + " "
    m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", s)
    if m:
        try:
            d = date.fromisoformat(m.group(1))
            s = s.replace(m.group(0), " ", 1)
        except ValueError:
            pass
    if d is None:
        m = re.search(r"\b(day after tomorrow|tomorrow|today|tonight)\b", s, re.I)
        if m:
            w = m.group(1).lower()
            d = today + timedelta(days={"today": 0, "tonight": 0, "tomorrow": 1, "day after tomorrow": 2}[w])
            s = s.replace(m.group(0), " ", 1)
    if d is None:
        m = re.search(r"\b(?:on |next |this )?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", s, re.I)
        if m:
            wd = WEEKDAYS.index(m.group(1).lower())
            delta = (wd - today.weekday()) % 7
            if delta == 0 or "next" in m.group(0).lower():
                delta = delta or 7
            d = today + timedelta(days=delta)
            s = s.replace(m.group(0), " ", 1)
    m = re.search(r"\bat (\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", s, re.I)
    if m:
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        if 0 <= h < 24 and 0 <= mi < 60:
            t = time(h, mi)
            s = s.replace(m.group(0), " ", 1)
    return d, t, _norm(s)


def _estimate(s: str) -> tuple[int | None, str]:
    m = re.search(r"\bfor (\d{1,3})\s*(minutes|minute|mins|min|hours|hour|hrs|hr|h)\b", s, re.I)
    if not m:
        return None, s
    n = int(m.group(1))
    mins = n * 60 if m.group(2).lower().startswith("h") else n
    return mins, _norm(s.replace(m.group(0), " ", 1))


def _priority(s: str) -> tuple[int | None, str]:
    for pat, val in ((r"\b(urgent|high priority|top priority)\b", 1), (r"\blow priority\b", 5)):
        m = re.search(pat, s, re.I)
        if m:
            return val, _norm(s.replace(m.group(0), " ", 1))
    return None, s


def _clean_title(s: str) -> str:
    s = re.sub(r"^(to|called|named|for|that|:)\s+", "", _norm(s), flags=re.I)
    return s.strip(" .,:;-")[:300]


def _freq(s: str) -> tuple[dict | None, str]:
    low = s.lower()
    m = re.search(r"\b(every ?day|daily|each day)\b", low)
    if m:
        return {"freq": "daily"}, _norm(s.replace(s[m.start():m.end()], " ", 1))
    m = re.search(r"\b(weekdays|every weekday|monday to friday|mon-fri)\b", low)
    if m:
        return {"freq": "weekdays"}, _norm(s.replace(s[m.start():m.end()], " ", 1))
    m = re.search(r"\bevery ((?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*(?:,| and | & )?\s*)+)", low)
    if m:
        days = sorted({ABBR[w[:3]] for w in re.findall(r"(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*", m.group(1))})
        return {"freq": "weekly", "days": days}, _norm(s.replace(s[m.start():m.end()], " ", 1))
    m = re.search(r"\b(weekly|every week)\b", low)
    if m:
        return {"freq": "weekly"}, _norm(s.replace(s[m.start():m.end()], " ", 1))
    return None, s


def parse(text: str, today: date, workspace: str) -> Intent | None:
    t = _norm(text)
    low = t.lower().rstrip("?.! ")
    if not low:
        return None

    if re.fullmatch(r"(help|what can you do|commands|how do (i|you) use (this|you))", low):
        return Intent("help")

    if re.fullmatch(r"(?:please )?(?:plan|schedule|organi[sz]e|arrange)\s+(?:my |the )?(?:day|today|tasks)|plan my day for me|auto[- ]?plan(?: my day)?", low):
        return Intent("plan_day")

    # ---- delete / complete / edit an existing task or routine (matched by its title)
    m = re.match(r"(?:please )?(?:delete|remove|cancel)\s+(?:the |my )?(task|routine)\s+(.+)$", t, re.I)
    if m:
        return Intent("delete_item", {"obj": m.group(1).lower(), "name": _clean_title(m.group(2))})
    m = re.match(r"(?:please )?(?:delete|remove)\s+(?:the |my )?(?!(?:task|routine)\b)(.{2,100})$", t, re.I)
    if m and not re.search(r"\b(document|doc|file|account|chat|conversation|history)s?\b", m.group(1), re.I):
        return Intent("delete_item", {"obj": "any", "name": _clean_title(m.group(1))})
    m = re.match(r"(?:please )?(?:mark|complete|finish)\s+(?:the |my )?(task|routine)\s+(.+?)(?:\s+(?:as\s+)?(?:done|complete|completed|finished))?$", t, re.I)
    if m:
        return Intent("complete_item", {"obj": m.group(1).lower(), "name": _clean_title(m.group(2))})
    m = re.match(r"(?:please )?(rename|change|edit|update|reschedule|move|postpone)\s+(?:the |my )?(task|routine)\s+(.+?)\s+(?:to|as|for)\s+(.+)$", t, re.I)
    if m:
        verb, obj, name, rest = m.group(1).lower(), m.group(2).lower(), _clean_title(m.group(3)), m.group(4)
        changes: dict = {}
        if verb != "rename":
            if obj == "task":
                d, tm, left = parse_when(rest, today)
                pr, left = _priority(left)
                if (d or tm or pr) and not _clean_title(left):
                    if d:
                        changes["date"] = d.isoformat()
                    if tm:
                        changes["time"] = tm.strftime("%H:%M")
                    if pr:
                        changes["priority"] = pr
            else:
                rule, left = _freq(rest)
                mins, left = _estimate(left)
                _, tm, left = parse_when(left, today)
                if (rule or tm or mins) and not _clean_title(left):
                    if rule:
                        changes["rule"] = rule
                    if tm:
                        changes["start_time"] = tm.strftime("%H:%M")
                    if mins:
                        changes["duration"] = mins
        if not changes:
            new = _clean_title(rest)
            if not new:
                return Intent("clarify", {"ask": f"What should the {obj} be renamed to?"})
            changes["title"] = new
        return Intent("edit_item", {"obj": obj, "name": name, "changes": changes})

    # ---- create routine
    m = re.match(r"(?:please )?(?:add|create|set up|setup|make|new)\s+(?:a |an |the )?(?:new )?routine\b(.*)$", t, re.I)
    if m:
        rest = m.group(1)
        rule, rest = _freq(rest)
        mins, rest = _estimate(rest)
        _, tm, rest = parse_when(rest, today)
        title = _clean_title(rest)
        if not title:
            return Intent("clarify", {"ask": "What should the routine be called? Example: create routine Morning walk every day at 6am for 30 minutes."})
        if rule is None:
            return Intent("clarify", {"ask": f"How often should “{title}” repeat: daily, weekdays, weekly, or on specific days (e.g. every Monday)?",
                                      "pending": {"kind": "create_routine", "title": title}})
        return Intent("create_routine", {"title": title, "rule": rule, "start_time": tm.strftime("%H:%M") if tm else None,
                                         "duration": mins or 30})

    # ---- create task
    m = re.match(r"(?:please )?(?:add|create|make|new)\s+(?:a |an |the )?(?:new )?task\b(.*)$", t, re.I) or \
        re.match(r"(?:please )?remind me to\s+(.*)$", t, re.I)
    if m:
        rest = m.group(1)
        mins, rest = _estimate(rest)
        pr, rest = _priority(rest)
        d, tm, rest = parse_when(rest, today)
        title = _clean_title(rest)
        if not title:
            return Intent("clarify", {"ask": "What is the task? Example: add task buy groceries tomorrow at 5pm."})
        return Intent("create_task", {"title": title, "date": d.isoformat() if d else None,
                                      "time": tm.strftime("%H:%M") if tm else None, "estimate": mins, "priority": pr or 3})

    # ---- from documents
    m = re.search(r"\b(?:create|extract|find|make|add|pull)\b.*\b(?:tasks?|to-?dos?|action items?)\b.*\b(?:from|in)\b\s+(?:my |the )?(?:document|doc|file|upload)s?\s*(.*)$", low)
    if m:
        return Intent("doc_tasks", {"hint": _norm(m.group(1)).strip("“”\"' ")})

    # ---- navigation
    m = re.match(r"(?:please )?(?:go to|goto|open|show me|show|take me to|navigate to|switch to|view)\s+(?:the |my )?(.+)$", low)
    if m:
        target = m.group(1).strip()
        if re.fullmatch(r"(documents?|docs|files|uploads?)", target):
            return Intent("open_documents")
        table = NAV_PERSONAL if workspace == "personal" else NAV_PROFESSIONAL
        for path, words in table.items():
            if any(target == w or target == w + " page" or target == w + " tab" for w in words):
                return Intent("navigate", {"path": path})
        other = NAV_PROFESSIONAL if workspace == "personal" else NAV_PERSONAL
        for words in other.values():
            if any(target == w for w in words):
                return Intent("clarify", {"ask": f"“{target}” is not available in your {workspace} workspace."})
    if re.fullmatch(r"(upload|add) (a |my )?(document|doc|file)s?", low):
        return Intent("open_documents")

    # ---- natural phrasings
    m = re.match(r"(?:please )?(?:i (?:need|have|want|got) to|i must|don'?t forget to|do not forget to|todo:?|to-?do:?)\s+(.+)$", t, re.I)
    if m:
        rest = m.group(1)
        rule, rest2 = _freq(rest)
        if rule:
            mins, rest2 = _estimate(rest2)
            _, tm, rest2 = parse_when(rest2, today)
            title = _clean_title(rest2)
            if title:
                return Intent("create_routine", {"title": title, "rule": rule, "start_time": tm.strftime("%H:%M") if tm else None, "duration": mins or 30})
        mins, rest = _estimate(rest)
        pr, rest = _priority(rest)
        d, tm, rest = parse_when(rest, today)
        title = _clean_title(rest)
        if title:
            return Intent("create_task", {"title": title, "date": d.isoformat() if d else None,
                                          "time": tm.strftime("%H:%M") if tm else None, "estimate": mins, "priority": pr or 3})
    m = re.match(r"(?:please )?(?:add|put|place)\s+(.+?)\s+(?:to|on|in|into)\s+(?:my |the )?(?:tasks?|to-?do(?: list)?|list|dashboard)$", t, re.I)
    if m:
        mins, rest = _estimate(m.group(1))
        pr, rest = _priority(rest)
        d, tm, rest = parse_when(rest, today)
        title = _clean_title(rest)
        if title:
            return Intent("create_task", {"title": title, "date": d.isoformat() if d else None,
                                          "time": tm.strftime("%H:%M") if tm else None, "estimate": mins, "priority": pr or 3})
    m = re.match(r"(?:i(?:'ve| have)? (?:finished|completed|done)|i'?m done with|done with|finished|completed)\s+(?:the |my )?(.+)$", t, re.I)
    if m and not re.match(r"(?:the |my )?(?:task|routine)s?$", m.group(1).strip(), re.I):
        return Intent("complete_item", {"obj": "any", "name": _clean_title(m.group(1))})
    if re.search(r"\b(what('?s| is| do i have| have i got)?|anything|show|list|tell me)\b.*\b(today|due|pending|on my plate|to do|scheduled|plan)\b", low) and not re.search(r"\b(document|file|pdf)\b", low):
        return Intent("list_today")

    # ---- loose "add/create X": a task unless it repeats
    m = re.match(r"(?:please )?(?:add|create|make|schedule|set up)\s+(?:a |an |the |my )?(.{2,120})$", t, re.I)
    if m and len(m.group(1).split()) <= 14 and not re.search(r"\b(document|doc|file|account|workspace|connection|calendar|reminder)s?\b", m.group(1), re.I):
        rest = m.group(1)
        rule, rest2 = _freq(rest)
        mins, rest2 = _estimate(rest2 if rule else rest)
        if rule:
            _, tm, rest2 = parse_when(rest2, today)
            title = _clean_title(rest2)
            if title:
                return Intent("create_routine", {"title": title, "rule": rule, "start_time": tm.strftime("%H:%M") if tm else None, "duration": mins or 30})
        else:
            pr, rest2 = _priority(rest2)
            d, tm, rest2 = parse_when(rest2, today)
            title = _clean_title(rest2)
            if title:
                return Intent("create_task", {"title": title, "date": d.isoformat() if d else None,
                                              "time": tm.strftime("%H:%M") if tm else None, "estimate": mins, "priority": pr or 3})

    # ---- questions about the user's own data
    if re.search(r"\b(what('?s| is| do i have)|show|list)\b.*\b(today|due today|on my plate)\b", low) or low in ("my day", "today"):
        return Intent("list_today")
    if re.search(r"\b(how (much|many)|progress|completed|done)\b.*\b(task|work|completed|done|finish)", low) or low in ("my progress", "progress"):
        return Intent("progress")
    return None

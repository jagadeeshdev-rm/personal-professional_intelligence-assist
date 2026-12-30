"""Public (signed-out) assistant. Answers only from this fixed list: no user data, no model, no guessing."""

from __future__ import annotations

import re

from .retrieval import tokens

FAQ = [
    ("What is Falcon Intelligence?",
     "Falcon Intelligence is one platform with two separate dashboards: a private Personal dashboard (tasks, routines, "
     "goals, reminders, calendar) and a Professional dashboard for organizations (assignments, approvals, reports)."),
    ("Can my manager see my personal data?",
     "No. Personal data is owner-only. Managers, admins and reports can never read your personal tasks, calendar or notes."),
    ("Can I use one email for both personal and professional?",
     "No. Each email is one account type, chosen when you register. Use a different email for the other type."),
    ("How do I create an account?",
     "Choose Create one on the sign-in form, pick Personal or Professional, and fill in your name, email and password."),
    ("How do I sign in?",
     "Pick your account type (Personal or Professional), then enter your email and password."),
    ("How do professional accounts get access to an organization?",
     "An organization administrator invites you by email. Sign in with a Professional account and open the invitation link."),
    ("What does the AI do?",
     "It reads email and calendar you connect (read-only), and suggests tasks with the reason and the exact source line. "
     "Nothing is created without your approval, except tasks you ask the chatbot to create yourself."),
    ("Which integrations are supported?",
     "Google Calendar, Gmail, Microsoft Calendar and Outlook Mail, all read-only. You connect them from the Connections page after signing in."),
    ("Can I talk to the assistant?",
     "Yes. After you sign in, the assistant accepts typed or spoken commands such as add task buy groceries tomorrow, "
     "create routine morning walk every day at 6am, or open calendar."),
    ("Does it work on mobile?",
     "Yes. The whole app works on phones, tablets and desktops."),
    ("Is the assistant allowed to make things up?",
     "No. It answers only from your own documents and data, quotes its sources, and says so when it does not know."),
]
INDEX = [(set(tokens(q + " " + a)), q, a) for q, a in FAQ]
GREET = "Hi! I can answer questions about Falcon Intelligence. Sign in to let me manage your tasks, routines and documents."


def answer(text: str) -> dict:
    low = text.lower().strip()
    if re.fullmatch(r"(hi|hello|hey|hola|namaste)[ !.]*", low):
        return {"text": GREET, "suggestions": [q for q, _ in FAQ[:4]]}
    q = set(tokens(text))
    if not q:
        return {"text": "Ask me about accounts, privacy, integrations or the AI.", "suggestions": [x for x, _ in FAQ[:4]]}
    best = max(INDEX, key=lambda e: len(e[0] & q) / (len(q) or 1))
    cover = len(best[0] & q) / len(q)
    if cover < 0.34:
        return {"text": "Sorry, that's not available here. I can answer questions about Falcon Intelligence.",
                "suggestions": [x for x, _ in FAQ[:4]]}
    return {"text": best[2], "suggestions": []}

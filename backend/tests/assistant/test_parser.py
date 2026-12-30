from datetime import date

import pytest

from apps.assistant import parser

TODAY = date(2026, 12, 9)  # a Wednesday


def p(text, ws="personal"):
    return parser.parse(text, TODAY, ws)


def test_add_task_with_date_time_estimate_priority():
    i = p("add task buy groceries tomorrow at 5pm for 30 minutes urgent")
    assert i.kind == "create_task"
    assert i.params == {"title": "buy groceries", "date": "2026-12-10", "time": "17:00", "estimate": 30, "priority": 1}


def test_remind_me_to_and_weekday():
    i = p("remind me to call mom on friday")
    assert i.kind == "create_task" and i.params["title"] == "call mom" and i.params["date"] == "2026-12-11"


def test_task_without_title_asks():
    assert p("add task").kind == "clarify"


@pytest.mark.parametrize("text,rule", [
    ("create routine morning walk every day at 6am for 45 minutes", {"freq": "daily"}),
    ("create routine gym weekdays at 7:30pm", {"freq": "weekdays"}),
    ("add routine yoga every monday and thursday", {"freq": "weekly", "days": [0, 3]}),
])
def test_create_routine(text, rule):
    i = p(text)
    assert i.kind == "create_routine" and i.params["rule"] == rule


def test_routine_without_frequency_asks_not_guesses():
    i = p("create routine read book")
    assert i.kind == "clarify" and i.params["pending"]["title"] == "read book"


def test_navigation_is_workspace_aware():
    assert p("open calendar").params["path"] == "/personal/calendar"
    assert p("go to reports", "professional").params["path"] == "/professional/reports"
    assert p("open reports", "personal").kind == "clarify"  # not available in personal
    assert p("open documents").kind == "open_documents"


def test_unknown_text_is_not_guessed():
    assert p("what is the capital of france") is None
    assert p("blah blah") is None


def test_data_questions():
    assert p("what's due today?").kind == "list_today"
    assert p("my progress").kind == "progress"
    assert p("create tasks from my document plan.txt").kind == "doc_tasks"

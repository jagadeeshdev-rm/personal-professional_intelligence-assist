import pytest
from django.utils import timezone

from tests.factories import build_world, make_project, make_task


@pytest.fixture
def w():
    return build_world()


@pytest.fixture
def proj(w):
    return make_project(w, owner=w.m_lead, members=[w.m_emp1, w.m_emp2], leads=[w.m_lead], name="Alpha")


def hist(task, to_status, days_ago=0, frm="in_progress", actor=None):
    """Status history row at a chosen time (history is append-only, so set the timestamp after create)."""
    from apps.professional_tasks.models import TaskStatusHistory

    h = TaskStatusHistory.objects.create(task=task, from_status=frm, to_status=to_status, actor_membership=actor)
    TaskStatusHistory.objects.filter(pk=h.pk).update(changed_at=timezone.now() - timezone.timedelta(days=days_ago))
    return h


@pytest.fixture
def data(w, proj):
    """A small, known work world."""
    from types import SimpleNamespace

    other = make_project(w, owner=w.m_dm_a, members=[w.m_emp3], name="Beta")
    t = SimpleNamespace(project=proj, other=other)
    t.progress = make_task(w, proj, w.m_emp1, status="in_progress", due_in_days=5, estimate_minutes=120, title="Build API")
    t.done = make_task(w, proj, w.m_emp1, status="completed", due_in_days=1, title="Design")
    hist(t.done, "completed", days_ago=2)
    t.blocked1 = make_task(w, proj, w.m_emp1, status="blocked", due_in_days=-1, title="Integrate",
                           blocked_reason="Waiting for vendor API")
    t.blocked2 = make_task(w, proj, w.m_emp2, status="blocked", due_in_days=3, title="Docs",
                           blocked_reason="waiting for vendor api.")
    t.postponed = make_task(w, proj, w.m_emp1, status="postponed", due_in_days=20, title="Refactor")
    t.theirs = make_task(w, other, w.m_emp3, status="in_progress", due_in_days=4, title="DEPT-B-SECRET-TASK")
    return t

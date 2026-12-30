from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from apps.access_control.permissions import IsPersonalOwner

from . import services
from .models import (
    DailyReflection,
    Goal,
    Habit,
    HabitCompletion,
    PersonalTask,
    PersonalWorkspace,
    Reminder,
    Routine,
    RoutineOccurrence,
    ScheduleBlock,
)
from .recurrence import occurrences
from .serializers import (
    BlockSerializer,
    GoalSerializer,
    HabitCompleteSerializer,
    HabitSerializer,
    OccurrenceSerializer,
    OnboardSerializer,
    PreferencesSerializer,
    ReflectionSerializer,
    ReminderSerializer,
    RoutineSerializer,
    SlotRequestSerializer,
    TaskSerializer,
    TaskStatusSerializer,
)


def _ws(request) -> PersonalWorkspace:
    # owner always comes from the authenticated user, never from client input
    return PersonalWorkspace.objects.select_related("preferences").get(
        owner_user_id=request.user.id
    )


class OnboardView(APIView):
    """Idempotent. Owner is always request.user; nothing identifying comes from the client."""

    permission_classes = [IsAuthenticated]
    serializer_class = OnboardSerializer

    def post(self, request):
        s = OnboardSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        _, created = PersonalWorkspace.objects.get_or_create(
            owner_user=request.user, defaults={"timezone": s.validated_data["timezone"]}
        )
        return Response({"onboarded": True}, status=201 if created else 200)


def _breakdown(qs) -> dict:
    """Task counts by outcome for the chart. Owner-scoped queryset supplied by the caller."""
    c = {"complete": 0, "partial": 0, "pending": 0, "postponed": 0, "skipped": 0}
    for st in qs.values_list("status", flat=True):
        c["pending" if st == "todo" else st] = c.get("pending" if st == "todo" else st, 0) + 1
    return c


def _level(ws, streak, total_today, done_today) -> dict:
    lv = services.progress_level(ws)
    ach = [
        ("first_step", "First step", "Complete your first task", "🚀", lv["tasks_done"], 1),
        ("ten_done", "Getting going", "Complete 10 tasks", "⚡", lv["tasks_done"], 10),
        ("fifty_done", "Unstoppable", "Complete 50 tasks", "🏆", lv["tasks_done"], 50),
        ("routine_20", "Routine master", "Finish 20 routine days", "🔁", lv["routines_done"], 20),
        ("streak_3", "On a roll", "3-day streak", "🔥", streak, 3),
        ("streak_7", "Week warrior", "7-day streak", "🦅", streak, 7),
        ("clear_day", "Clear day", "Finish everything planned today", "🌟", 1 if total_today and done_today == total_today else 0, 1),
    ]
    lv["achievements"] = [{"id": i, "title": t, "desc": d, "icon": ic, "progress": min(p, n), "target": n, "earned": p >= n}
                          for i, t, d, ic, p, n in ach]
    return lv


class PlanDayView(APIView):
    """One click: schedule today's open tasks into free time. Returns what was placed and what did not fit."""

    permission_classes = [IsPersonalOwner]

    def post(self, request):
        ws = _ws(request)
        return Response(services.plan_day(ws, request.user.id))


class OverviewView(APIView):
    permission_classes = [IsPersonalOwner]

    def get(self, request):
        ws = _ws(request)
        today = services.today_in(ws)
        tasks = PersonalTask.objects.filter(workspace=ws, current_date=today)
        total, done = tasks.count(), tasks.filter(status="complete").count()
        for r in Routine.objects.filter(workspace=ws, active=True):
            if today in occurrences(r.recurrence_rule, r.start_date, r.end_date, today, today):
                total += 1
                done += RoutineOccurrence.objects.filter(
                    routine=r, date=today, status="complete"
                ).count()
        week_start = today - timedelta(days=6)
        days = []
        for n in range(7):
            d = week_start + timedelta(days=n)
            dq = PersonalTask.objects.filter(workspace=ws, current_date=d)
            days.append({"date": str(d), "label": d.strftime("%a"), "done": dq.filter(status="complete").count(),
                         "total": dq.count()})
        done_on = lambda d: PersonalTask.objects.filter(workspace=ws, current_date=d, status="complete").exists()  # noqa: E731
        d, streak = (today if done_on(today) else today - timedelta(days=1)), 0
        while done_on(d):
            streak += 1
            d -= timedelta(days=1)
        today_routines = []
        for r in Routine.objects.filter(workspace=ws, active=True).order_by("start_time", "id"):
            if today in occurrences(r.recurrence_rule, r.start_date, r.end_date, today, today):
                occ = RoutineOccurrence.objects.filter(routine=r, date=today).first()
                today_routines.append({"id": r.id, "title": r.title,
                                       "start_time": r.start_time.strftime("%H:%M") if r.start_time else None,
                                       "status": occ.status if occ else "todo"})
        open_tasks = PersonalTask.objects.filter(workspace=ws, current_date__lte=today).exclude(
            status__in=["complete", "skipped"]).order_by("due_at", "priority", "id")
        today_tasks = [{"id": t.id, "title": t.title, "status": t.status, "priority": t.priority,
                        "due_at": t.due_at} for t in open_tasks[:8]]
        return Response(
            {
                "timezone": ws.timezone,
                "preferences": PreferencesSerializer(ws.preferences).data,
                "today": {
                    "date": str(today),
                    "timezone": ws.timezone,
                    "completion": {"done": done, "total": total},
                    "breakdown": _breakdown(tasks),
                },
                "week": {
                    "breakdown": _breakdown(
                        PersonalTask.objects.filter(
                            workspace=ws, current_date__gte=week_start, current_date__lte=today
                        )
                    )
                },
                "all": {"breakdown": _breakdown(PersonalTask.objects.filter(workspace=ws))},
                "level": _level(ws, streak, total, done),
                "days": days,
                "streak": streak,
                "today_tasks": today_tasks,
                "today_routines": today_routines,
                "counts": {"tasks": PersonalTask.objects.filter(workspace=ws).count(),
                           "routines": Routine.objects.filter(workspace=ws).count()},
            }
        )


class PreferencesView(APIView):
    permission_classes = [IsPersonalOwner]
    serializer_class = PreferencesSerializer

    def patch(self, request):
        ws = _ws(request)
        s = PreferencesSerializer(ws.preferences, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        return Response({"timezone": ws.timezone, "preferences": s.data})


class ScopedViewSet(ModelViewSet):
    """Every query is filtered by the caller's server-derived workspace. Foreign pk => 404."""

    permission_classes = [IsPersonalOwner]
    model = None

    def get_queryset(self):
        return self.model.objects.filter(workspace_id=self.request.workspace_ctx.workspace_id)

    def perform_create(self, serializer):
        serializer.save(workspace_id=self.request.workspace_ctx.workspace_id)

    def filter_params(self, qs, params):
        return qs

    def list(self, request, *args, **kwargs):
        """Plain array by default (unchanged). With ?page=N it is paginated and filterable:
        {count, page, page_size, results}. Always scoped to the caller's workspace."""
        qs = self.filter_params(self.get_queryset(), request.query_params)
        if "page" not in request.query_params:
            return Response(self.get_serializer(qs, many=True).data)
        try:
            size = min(50, max(1, int(request.query_params.get("page_size", 10))))
            page = max(1, int(request.query_params["page"]))
        except ValueError:
            return Response({"detail": "page and page_size must be numbers."}, status=400)
        count = qs.count()
        pages = max(1, -(-count // size))
        page = min(page, pages)
        rows = qs[(page - 1) * size : page * size]
        return Response({"count": count, "page": page, "pages": pages, "page_size": size,
                         "results": self.get_serializer(rows, many=True).data})


class TaskViewSet(ScopedViewSet):
    model = PersonalTask
    serializer_class = TaskSerializer

    SORTS = {"newest": "-id", "oldest": "id", "due": "due_at", "priority": "priority", "title": "title"}

    def filter_params(self, qs, p):
        from django.db.models import Q

        if q := p.get("q", "").strip():
            qs = qs.filter(Q(title__icontains=q) | Q(notes__icontains=q))
        if st := p.get("status"):
            wanted = [("todo" if s == "pending" else s) for s in st.split(",") if s]
            qs = qs.filter(status__in=wanted)
        if pr := p.get("priority"):
            qs = qs.filter(priority__in=[int(x) for x in pr.split(",") if x.isdigit()])
        if f := p.get("date_from"):
            qs = qs.filter(current_date__gte=f)
        if t := p.get("date_to"):
            qs = qs.filter(current_date__lte=t)
        return qs.order_by(self.SORTS.get(p.get("sort", ""), "-id"), "id") if "page" in p else qs

    def perform_destroy(self, instance):
        ScheduleBlock.objects.filter(
            workspace_id=instance.workspace_id, object_type="task", object_id=instance.id
        ).delete()
        instance.delete()

    def perform_create(self, serializer):
        ws = _ws(self.request)
        today = services.today_in(ws)
        serializer.save(workspace_id=ws.id, planned_date=today, current_date=today)

    @action(detail=True, methods=["post"], serializer_class=TaskStatusSerializer)
    def status(self, request, pk=None):
        task = self.get_object()
        s = TaskStatusSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.set_task_status(_ws(request), request.user.id, task, s.validated_data)
        return Response(TaskSerializer(task).data)

    def _slot(self, request, pk):
        task = self.get_object()
        s = SlotRequestSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        ws = _ws(request)
        return ws, task, services.plan_task(ws, task, s.validated_data.get("earliest"))

    @action(
        detail=True,
        methods=["post"],
        url_path="suggest-slot",
        serializer_class=SlotRequestSerializer,
    )
    def suggest_slot(self, request, pk=None):
        _, _, r = self._slot(request, pk)
        slot = {"start": r.slot.start, "end": r.slot.end} if r.slot else None
        return Response({"slot": slot, "code": r.code, "reason": r.reason})

    @action(detail=True, methods=["post"], serializer_class=SlotRequestSerializer)
    def schedule(self, request, pk=None):
        ws, task, r = self._slot(request, pk)
        if not r.slot:
            return Response({"slot": None, "code": r.code, "reason": r.reason}, status=409)
        block, _ = ScheduleBlock.objects.update_or_create(
            workspace=ws,
            object_type="task",
            object_id=task.id,
            defaults={"title": task.title, "start_at": r.slot.start, "end_at": r.slot.end},
        )
        return Response(
            {
                "block": BlockSerializer(block).data,
                "slot": {"start": r.slot.start, "end": r.slot.end},
                "code": "ok",
                "reason": "",
            },
            status=201,
        )


class RoutineViewSet(ScopedViewSet):
    model = Routine
    serializer_class = RoutineSerializer

    def filter_params(self, qs, p):
        if q := p.get("q", "").strip():
            qs = qs.filter(title__icontains=q)
        if f := p.get("freq"):
            qs = qs.filter(recurrence_rule__freq=f)
        if p.get("active") in ("true", "false"):
            qs = qs.filter(active=p["active"] == "true")
        return qs.order_by("-id") if "page" in p else qs

    def perform_destroy(self, instance):
        ScheduleBlock.objects.filter(
            workspace_id=instance.workspace_id, object_type="routine", object_id=instance.id
        ).delete()
        instance.delete()  # occurrences cascade

    @action(detail=True, methods=["post"], serializer_class=OccurrenceSerializer)
    def occurrence(self, request, pk=None):
        routine = self.get_object()
        s = OccurrenceSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if d["status"] == "todo":  # undo: clear the day's mark
            RoutineOccurrence.objects.filter(routine=routine, date=d["date"]).delete()
            services.log(_ws(request), request.user.id, "routine", routine.id, "todo", {"date": str(d["date"])})
            return Response({"date": str(d["date"]), "status": "todo", "note": ""})
        occ, _ = RoutineOccurrence.objects.update_or_create(
            routine=routine,
            date=d["date"],
            defaults={"status": d["status"], "note": d.get("note", "")},
        )
        services.log(
            _ws(request),
            request.user.id,
            "routine",
            routine.id,
            d["status"],
            {"date": str(d["date"])},
        )
        return Response({"date": str(occ.date), "status": occ.status, "note": occ.note})


class GoalViewSet(ScopedViewSet):
    model = Goal
    serializer_class = GoalSerializer


class HabitViewSet(ScopedViewSet):
    model = Habit
    serializer_class = HabitSerializer

    @action(detail=True, methods=["post"], serializer_class=HabitCompleteSerializer)
    def complete(self, request, pk=None):
        habit = self.get_object()
        s = HabitCompleteSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        HabitCompletion.objects.get_or_create(habit=habit, date=s.validated_data["date"])
        return Response(HabitSerializer(habit).data)


class ReminderViewSet(ScopedViewSet):
    model = Reminder
    serializer_class = ReminderSerializer

    def filter_params(self, qs, p):
        if q := p.get("q", "").strip():
            qs = qs.filter(title__icontains=q)
        return qs.order_by("-id") if "page" in p else qs

    @action(detail=True, methods=["post"], url_path="remind-now", serializer_class=ReminderSerializer)
    def remind_now(self, request, pk=None):
        """Manual reminder: raises the in-app notification right now (the scheduled ones come from the timer)."""
        from apps.notifications.services import notify

        r = self.get_object()
        ws = _ws(request)
        notify(workspace_type="personal", workspace_id=ws.id, recipient=ws.owner_user, type="reminder",
               title=r.title, object_ref=f"reminder:{r.id}")
        return Response({"sent": True})


class ReflectionViewSet(ScopedViewSet):
    model = DailyReflection
    serializer_class = ReflectionSerializer


class BlockViewSet(ScopedViewSet):
    model = ScheduleBlock
    serializer_class = BlockSerializer

    def _out(self, ws, block, status):
        return Response(
            {
                "block": BlockSerializer(block).data,
                "conflicts": services.conflicts_for(ws, block.start_at, block.end_at, block.id),
            },
            status=status,
        )

    def create(self, request, *args, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        ws = _ws(request)
        extra = {"object_type": "protected"} if s.validated_data.get("is_protected") else {}
        block = s.save(workspace_id=ws.id, **extra)
        return self._out(ws, block, 201)

    def update(self, request, *args, **kwargs):
        block = self.get_object()
        s = self.get_serializer(block, data=request.data, partial=kwargs.get("partial", False))
        s.is_valid(raise_exception=True)
        block = s.save()
        return self._out(_ws(request), block, 200)


class ScheduleView(APIView):
    """Day / week / agenda views of the owner's schedule."""

    permission_classes = [IsPersonalOwner]

    def get(self, request):
        view = request.query_params.get("view", "day")
        if view not in ("day", "week", "agenda", "month"):
            return Response({"detail": "view must be day, week, agenda or month."}, status=400)
        ws = _ws(request)
        try:
            d = (
                datetime.strptime(request.query_params["date"], "%Y-%m-%d").date()
                if "date" in request.query_params
                else services.today_in(ws)
            )
        except ValueError:
            return Response({"detail": "date must be YYYY-MM-DD."}, status=400)
        lo, hi, lo_utc, hi_utc = services._range(ws, view, d)
        tz = ZoneInfo(ws.timezone)

        blocks = ScheduleBlock.objects.filter(
            workspace=ws, start_at__lt=hi_utc, end_at__gt=lo_utc
        ).order_by("start_at")
        rows = []
        for r in Routine.objects.filter(workspace=ws, active=True):
            occ = {
                o.date: o
                for o in RoutineOccurrence.objects.filter(routine=r, date__gte=lo, date__lt=hi)
            }
            for day in occurrences(
                r.recurrence_rule, r.start_date, r.end_date, lo, hi - services.timedelta(days=1)
            ):
                rows.append(
                    {
                        "routine_id": r.id,
                        "title": r.title,
                        "date": str(day),
                        "start_time": r.start_time.strftime("%H:%M") if r.start_time else None,
                        "duration_minutes": r.duration_minutes,
                        "flexibility": r.flexibility,
                        "status": occ[day].status if day in occ else "planned",
                    }
                )
        tasks = PersonalTask.objects.filter(workspace=ws, current_date__gte=lo, current_date__lt=hi)
        data = {
            "view": view,
            "range": {"from": str(lo), "to": str(hi)},
            "timezone": ws.timezone,
            "blocks": BlockSerializer(blocks, many=True).data,
            "routines": rows,
            "tasks": TaskSerializer(tasks, many=True).data,
            "reminders": ReminderSerializer(
                Reminder.objects.filter(workspace=ws, enabled=True), many=True
            ).data,
        }
        done = sum(1 for t in tasks if t.status == "complete") + sum(
            1 for r in rows if r["status"] == "complete"
        )
        data["progress"] = {"done": done, "total": tasks.count() + len(rows)}
        if view == "agenda":
            items = [
                {"kind": "block", "title": b.title, "at": b.start_at.isoformat()} for b in blocks
            ]
            for r in rows:
                t = r["start_time"] or "00:00"
                at = datetime.combine(
                    datetime.strptime(r["date"], "%Y-%m-%d").date(),
                    time(*map(int, t.split(":"))),
                    tzinfo=tz,
                )
                items.append({"kind": "routine", "title": r["title"], "at": at.isoformat()})
            for t in tasks:
                at = t.due_at or datetime.combine(t.current_date, time(0), tzinfo=tz)
                items.append({"kind": "task", "title": t.title, "at": at.isoformat()})
            data["items"] = sorted(items, key=lambda i: datetime.fromisoformat(i["at"]))
        return Response(data)


class ScheduleRefreshView(APIView):
    """Re-import calendar events and re-flow flexible blocks for the caller's own workspace."""

    permission_classes = [IsPersonalOwner]

    def post(self, request):
        from .automation import refresh

        return Response(refresh(_ws(request)))

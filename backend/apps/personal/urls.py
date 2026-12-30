from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("personal/tasks", views.TaskViewSet, basename="personal-task")
router.register("personal/routines", views.RoutineViewSet, basename="personal-routine")
router.register("personal/goals", views.GoalViewSet, basename="personal-goal")
router.register("personal/habits", views.HabitViewSet, basename="personal-habit")
router.register("personal/reminders", views.ReminderViewSet, basename="personal-reminder")
router.register("personal/reflections", views.ReflectionViewSet, basename="personal-reflection")
router.register("personal/blocks", views.BlockViewSet, basename="personal-block")

urlpatterns = [
    path("personal/onboard/", views.OnboardView.as_view()),
    path("personal/overview/", views.OverviewView.as_view()),
    path("personal/plan-day/", views.PlanDayView.as_view()),
    path("personal/preferences/", views.PreferencesView.as_view()),
    path("personal/schedule/", views.ScheduleView.as_view()),
    path("personal/schedule/refresh/", views.ScheduleRefreshView.as_view()),
    *router.urls,
]

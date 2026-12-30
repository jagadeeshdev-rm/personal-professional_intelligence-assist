from django.urls import path

from . import views as v

urlpatterns = [
    path("professional/tasks/", v.TaskListCreateView.as_view()),
    path("professional/tasks/<int:pk>/", v.TaskDetailView.as_view()),
    path("professional/tasks/<int:pk>/assign/", v.AssignView.as_view()),
    path("professional/tasks/<int:pk>/transition/", v.TransitionView.as_view()),
    path("professional/tasks/<int:pk>/submit/", v.SubmitView.as_view()),
    path("professional/tasks/<int:pk>/dependencies/", v.DependencyView.as_view()),
    path("professional/tasks/<int:pk>/suggest-slot/", v.SuggestSlotView.as_view()),
    path("professional/tasks/<int:pk>/schedule/", v.ScheduleTaskView.as_view()),
    path("professional/availability/", v.AvailabilityView.as_view()),
    path("professional/schedule/", v.MyScheduleView.as_view()),
    path("manager/approvals/", v.ApprovalListView.as_view()),
    path("manager/approvals/<int:pk>/decide/", v.ApprovalDecideView.as_view()),
    path("professional/my-requests/", v.MyRequestsView.as_view()),
    path("org/scheduling-policy/", v.PolicyView.as_view()),
    path("manager/reviews/", v.ReviewCreateView.as_view()),
    path("manager/members/", v.ManagerMembersView.as_view()),
    path("manager/members/<int:membership_id>/dashboard/", v.ManagerDashboardView.as_view()),
]

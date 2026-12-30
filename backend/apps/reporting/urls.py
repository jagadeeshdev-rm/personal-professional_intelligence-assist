from django.urls import path

from . import views

urlpatterns = [
    path("reports/team/", views.TeamView.as_view()),
    path("reports/team/export/", views.TeamExportView.as_view()),
    path("reports/project/<int:pk>/", views.ProjectView.as_view()),
    path("reports/member/<int:membership_id>/", views.MemberView.as_view()),
    path("reports/insights/", views.InsightsView.as_view()),
    path("reports/weekly/", views.WeeklyView.as_view()),
]

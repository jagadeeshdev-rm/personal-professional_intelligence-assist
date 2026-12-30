from django.urls import path

from . import views as v

urlpatterns = [
    path("professional/projects/", v.ProjectListCreateView.as_view()),
    path("professional/projects/<int:pk>/", v.ProjectDetailView.as_view()),
    path("professional/projects/<int:pk>/members/", v.ProjectMembersView.as_view()),
    path("professional/projects/<int:pk>/milestones/", v.MilestonesView.as_view()),
    path("professional/milestones/<int:pk>/", v.MilestoneDetailView.as_view()),
    path("org/departments/", v.DepartmentsView.as_view()),
    path("org/teams/", v.TeamsView.as_view()),
    path("org/reporting-relationships/", v.ReportingRelationshipsView.as_view()),
]

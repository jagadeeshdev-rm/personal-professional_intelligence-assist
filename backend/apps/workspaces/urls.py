from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.health, name="health"),
    path("me/workspaces/", views.MyWorkspacesView.as_view()),
    path("workspaces/select/", views.SelectWorkspaceView.as_view()),
    path("professional/me/", views.ProfessionalMeView.as_view()),
]

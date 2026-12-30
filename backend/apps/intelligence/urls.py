from django.urls import path

from . import views

urlpatterns = [
    path("ai/proposals/", views.ProposalList.as_view()),
    path("ai/proposals/<int:pk>/approve/", views.ProposalApprove.as_view()),
    path("ai/proposals/<int:pk>/reject/", views.ProposalReject.as_view()),
    path("ai/settings/", views.AISettings.as_view()),
    path("ai/briefing/", views.Briefing.as_view()),
]

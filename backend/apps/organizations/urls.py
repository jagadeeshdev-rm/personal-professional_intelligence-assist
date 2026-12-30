from django.urls import path

from . import views

urlpatterns = [
    path("org/invites/", views.InviteCreateView.as_view()),
    path("org/invites/accept/", views.InviteAcceptView.as_view()),
    path("org/memberships/", views.MembershipListView.as_view()),
]

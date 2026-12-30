from django.urls import path

from . import views, webhooks

urlpatterns = [
    path("personal/connections/", views.PersonalList.as_view()),
    path("personal/connections/<int:pk>/", views.PersonalDetail.as_view()),
    path("personal/connections/<int:pk>/sync/", views.PersonalSync.as_view()),
    path("personal/connections/sync-all/", views.PersonalSyncAll.as_view()),
    path("personal/connections/google/start/", views.PersonalStart.as_view(), {"provider": "google"}),
    path("personal/connections/microsoft/start/", views.PersonalStart.as_view(), {"provider": "microsoft"}),
    path("professional/connections/", views.ProList.as_view()),
    path("professional/connections/<int:pk>/", views.ProDetail.as_view()),
    path("professional/connections/<int:pk>/sync/", views.ProSync.as_view()),
    path("professional/connections/sync-all/", views.ProSyncAll.as_view()),
    path("professional/connections/google/start/", views.ProStart.as_view(), {"provider": "google"}),
    path("professional/connections/microsoft/start/", views.ProStart.as_view(), {"provider": "microsoft"}),
    path("integrations/<str:provider>/callback/", views.CallbackView.as_view()),
    path("webhooks/google/calendar/", webhooks.GoogleCalendarWebhook.as_view()),
    path("webhooks/google/gmail/", webhooks.GmailWebhook.as_view()),
    path("webhooks/microsoft/graph/", webhooks.GraphWebhook.as_view()),
]

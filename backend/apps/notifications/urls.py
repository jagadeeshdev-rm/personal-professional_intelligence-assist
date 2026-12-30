from django.urls import path

from . import views

urlpatterns = [
    path("notifications/", views.NotificationList.as_view()),
    path("notifications/tick/", views.Tick.as_view()),
    path("notifications/read-all/", views.MarkAllRead.as_view()),
    path("notifications/<int:pk>/read/", views.MarkRead.as_view()),
]

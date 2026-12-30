from django.urls import path

from . import views

urlpatterns = [
    path("assistant/chat/", views.ChatView.as_view()),
    path("assistant/conversations/", views.ConversationListView.as_view()),
    path("assistant/conversations/<int:pk>/", views.ConversationDetailView.as_view()),
    path("assistant/messages/<int:pk>/accept/", views.AcceptCandidatesView.as_view()),
    path("assistant/documents/", views.DocumentListView.as_view()),
    path("assistant/documents/<int:pk>/", views.DocumentDetailView.as_view()),
    path("public/assistant/", views.PublicChatView.as_view()),
]

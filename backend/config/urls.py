from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

api_v1 = [
    path("", include("apps.identity.urls")),
    path("", include("apps.workspaces.urls")),
    path("", include("apps.personal.urls")),
    path("", include("apps.organizations.urls")),
    path("", include("apps.projects.urls")),
    path("", include("apps.professional_tasks.urls")),
    path("", include("apps.integrations.urls")),
    path("", include("apps.intelligence.urls")),
    path("", include("apps.notifications.urls")),
    path("", include("apps.reporting.urls")),
    path("", include("apps.assistant.urls")),
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
]

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include(api_v1)),
]

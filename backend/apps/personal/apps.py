from django.apps import AppConfig


class PersonalConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.personal"

    def ready(self):
        from . import signals  # noqa: F401

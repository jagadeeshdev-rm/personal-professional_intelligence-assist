from importlib import import_module

from django.conf import settings


def ai_enabled() -> bool:
    if not settings.AI_ENABLED:
        return False
    if settings.AI_PROVIDER_CLASS.endswith("GeminiProvider") and not settings.GEMINI_API_KEY:
        return False
    return True


def get_provider():
    mod, _, cls = settings.AI_PROVIDER_CLASS.rpartition(".")
    return getattr(import_module(mod), cls)()

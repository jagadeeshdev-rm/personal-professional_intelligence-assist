from .base import ProviderAdapter


def get_adapter(provider: str) -> ProviderAdapter:
    if provider == "google":
        from .google import GoogleAdapter

        return GoogleAdapter()
    if provider == "microsoft":
        from .microsoft import MicrosoftAdapter

        return MicrosoftAdapter()
    raise ValueError("unknown provider")

class ProviderError(Exception):
    """Carries only a machine code. Never include provider response bodies (may hold content)."""

    transient = False

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class TransientProviderError(ProviderError):
    transient = True


class PermanentProviderError(ProviderError):
    transient = False

    @property
    def needs_reauth(self) -> bool:
        return self.code in {"invalid_grant", "unauthorized"}

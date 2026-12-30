class ProviderFailure(Exception):
    """Machine code only; never carries provider response bodies or prompt content."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code

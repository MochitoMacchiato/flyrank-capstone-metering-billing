class AppError(Exception):
    """An expected, client-facing error. Becomes a clean JSON response."""

    def __init__(self, status_code: int, error: str, message: str, headers: dict | None = None, **extra):
        self.status_code = status_code
        self.error = error
        self.message = message
        self.headers = headers
        self.extra = extra
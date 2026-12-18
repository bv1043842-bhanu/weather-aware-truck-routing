class ServiceError(Exception):
    """Base error safe to expose as a provider failure."""


class InputValidationError(ServiceError):
    """Raised when caller input cannot be sent to a provider."""


class ExternalServiceError(ServiceError):
    """Raised when an upstream service cannot provide a valid response."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
        transient: bool = False,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds
        self.transient = transient

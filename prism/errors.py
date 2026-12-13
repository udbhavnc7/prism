"""Error hierarchy. Each failure mode maps to an explicit API response."""

from __future__ import annotations


class PrismError(Exception):
    """Base class for all PRISM errors."""

    status_code = 400


class IngestError(PrismError):
    status_code = 422


class ResourceLimitError(PrismError):
    status_code = 413


class PlanValidationError(PrismError):
    """Raised when a plan fails independent validation. Invalid plans never run."""

    status_code = 400

    def __init__(self, message: str, issues: list | None = None) -> None:
        super().__init__(message)
        self.issues = issues or []


class MetricConflict(PrismError):
    status_code = 409


class ExecutionError(PrismError):
    status_code = 500


class ExecutionTimeout(ExecutionError):
    status_code = 504


class NotFoundError(PrismError):
    status_code = 404


class ForbiddenError(PrismError):
    status_code = 403

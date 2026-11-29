"""Domain errors. API routes translate these into HTTP responses in one place (main.py)."""
from __future__ import annotations


class TraceError(Exception):
    status_code = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFoundError(TraceError):
    status_code = 404


class ConflictError(TraceError):
    status_code = 409


class ModelUnavailableError(TraceError):
    """Raised when a trained model artifact is missing."""

    status_code = 503


class ExternalServiceError(TraceError):
    """Raised when an LLM or embedding API call fails."""

    status_code = 502

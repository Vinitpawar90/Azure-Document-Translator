"""Shared error type and helpers for calls to Azure services."""
import requests


class ServiceError(Exception):
    """Raised by services; routes turn it into an HTTP error for the frontend."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def azure_error_message(response: requests.Response, service: str = "Azure") -> str:
    try:
        error = response.json()["error"]
        return f"{service} error ({error.get('code', response.status_code)}): {error.get('message', response.text)}"
    except (ValueError, KeyError, TypeError, AttributeError):  # not Azure's usual error format
        return f"{service} error ({response.status_code}): {response.text or response.reason}"


def map_status(azure_status: int) -> int:
    # Pass client errors through; report Azure-side failures as 502 Bad Gateway
    if azure_status in (400, 401, 403, 404, 413, 415, 429):
        return azure_status
    return 502


def require_settings(missing: list, what: str) -> None:
    if missing:
        raise ServiceError(
            f"{what} is not configured. Fill in {', '.join(missing)} in backend/.env "
            "and restart the backend.",
            status_code=500,
        )

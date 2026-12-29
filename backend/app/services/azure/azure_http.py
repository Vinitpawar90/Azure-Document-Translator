"""One request to an Azure service, tried again when Azure is busy or briefly unreachable."""
import logging
from typing import Optional

import requests

from app.services import job
from app.services.errors import ServiceError

logger = logging.getLogger("uvicorn.error")

ATTEMPTS = 5
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_WAIT_SECONDS = 30


def send(service: str, method: str, url: str, **kwargs) -> requests.Response:
    """The response, whatever its status. Raises ServiceError when Azure cannot be reached.

    A request that timed out waiting for the answer is not repeated: Azure may have done
    (and billed) the work.
    """
    for attempt in range(1, ATTEMPTS + 1):
        job.check()
        last = attempt == ATTEMPTS
        try:
            response = requests.request(method, url, **kwargs)
        except requests.ConnectionError as exc:
            if last:
                raise _unreachable(service, exc) from exc
            reason, wait = type(exc).__name__, _backoff(attempt)
        except requests.RequestException as exc:
            raise _unreachable(service, exc) from exc
        else:
            if response.status_code not in RETRY_STATUSES or last:
                return response
            reason = str(response.status_code)
            wait = _retry_after(response) or _backoff(attempt)
        logger.warning("%s: %s; trying again in %.0f s", service, reason, wait)
        job.wait(wait)
    raise AssertionError("unreachable")


def _backoff(attempt: int) -> float:
    return float(2 ** (attempt - 1))  # 1, 2, 4, 8 seconds


def _retry_after(response: requests.Response) -> Optional[float]:
    try:
        return min(MAX_WAIT_SECONDS, max(0.0, float(response.headers["Retry-After"])))
    except (KeyError, ValueError):
        return None


def _unreachable(service: str, exc: Exception) -> ServiceError:
    logger.warning("Could not reach %s: %s", service, exc)  # details (addresses) stay in the log
    return ServiceError(f"Could not reach {service}. Please try again in a few minutes.")

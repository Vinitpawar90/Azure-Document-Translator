"""Sends requests to Azure, waiting and trying again while Azure says it is busy.

Azure answers 429 (too many requests) when calls come faster than the pricing tier allows
(the free F0 tier of Document Intelligence allows only a few a second, and pictures are read
several at a time), and 503 when the service is briefly overloaded. Neither means the request
was wrong: the same request succeeds a moment later. So every Azure call goes through send(),
which waits as long as Azure asks (Retry-After) and tries again, a limited number of times.
Any other answer, good or bad, is returned at once for the caller to handle.
"""
import logging
import random
import time
from typing import Optional

import requests

from app.services.errors import ServiceError

logger = logging.getLogger("uvicorn.error")

RETRY_STATUSES = (429, 503)
MAX_ATTEMPTS = 6               # the first try and up to 5 more
FIRST_WAIT_SECONDS = 1.0       # when Azure does not say how long: 1, 2, 4, 8 ... seconds
MAX_WAIT_SECONDS = 30.0        # longest single wait
MAX_TOTAL_WAIT_SECONDS = 90.0  # a request never waits longer than this in all


def send(method: str, url: str, *, service: str, **kwargs) -> requests.Response:
    """requests.request(method, url, **kwargs), tried again while Azure answers 429 or 503.

    Returns the last response (the caller checks its status). A network failure raises
    ServiceError. The body must be bytes or a dict (not an open file), so it can be sent again.
    """
    waited = 0.0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = requests.request(method, url, **kwargs)
        except requests.RequestException as exc:
            raise ServiceError(f"Could not reach {service}: {exc}") from exc

        if response.status_code not in RETRY_STATUSES or attempt == MAX_ATTEMPTS:
            return response
        wait = retry_wait(response, attempt)
        if waited + wait > MAX_TOTAL_WAIT_SECONDS:
            return response

        logger.info("%s is busy (%d); trying again in %.1f s (attempt %d of %d)",
                    service, response.status_code, wait, attempt + 1, MAX_ATTEMPTS)
        _sleep(wait)
        waited += wait
    return response  # not reached: the last attempt returns above


def retry_wait(response: requests.Response, attempt: int) -> float:
    """Seconds to wait before the next attempt.

    Azure's own advice (retry-after-ms, x-ms-retry-after-ms or Retry-After) when given,
    otherwise a doubling wait. A random extra of up to half is added, so calls that were
    refused together (pictures read at the same time) do not all come back together."""
    wait = _asked_wait(response)
    if wait is None:
        wait = FIRST_WAIT_SECONDS * 2 ** (attempt - 1)
    wait = max(wait, 0.1) * random.uniform(1.0, 1.5)
    return min(wait, MAX_WAIT_SECONDS)


def _asked_wait(response: requests.Response) -> Optional[float]:
    for header, scale in (("retry-after-ms", 0.001), ("x-ms-retry-after-ms", 0.001), ("Retry-After", 1.0)):
        value = response.headers.get(header)
        if value:
            try:
                return float(value) * scale
            except ValueError:
                continue  # Retry-After may also be a date; fall back to the doubling wait
    return None


def _sleep(seconds: float) -> None:
    time.sleep(seconds)

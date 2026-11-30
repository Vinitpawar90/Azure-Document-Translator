"""Identifies the browser making a request.

Until logins exist, each browser sends a random id (X-Client-Id header) that it keeps
in localStorage. History is scoped to that id. It is not a security boundary: with
logins it will be replaced by the signed-in user.
"""
import re
from typing import Optional

from fastapi import Request

CLIENT_HEADER = "X-Client-Id"
_VALID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def client_id_from(request: Request) -> Optional[str]:
    value = request.headers.get(CLIENT_HEADER, "")
    return value if _VALID.match(value) else None

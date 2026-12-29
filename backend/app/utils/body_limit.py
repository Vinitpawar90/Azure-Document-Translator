"""Refuses uploads that say they are too large, before any of the file is received."""
from starlette.responses import JSONResponse


class BodyLimit:
    def __init__(self, app, max_bytes: int):
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            length = dict(scope["headers"]).get(b"content-length", b"")
            if length.isdigit() and int(length) > self.max_bytes:
                await JSONResponse({"detail": "The file is too large."}, status_code=413)(scope, receive, send)
                return
        await self.app(scope, receive, send)

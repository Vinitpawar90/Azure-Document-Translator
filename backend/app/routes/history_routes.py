"""History of the calling browser (scoped by its X-Client-Id)."""
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from app.config.settings import settings
from app.routes.translate_routes import content_disposition
from app.services.records import audit_service, file_store, history_service
from app.utils.client import client_id_from
from app.utils.file_validator import ALLOWED_TYPES

router = APIRouter(prefix="/history", tags=["history"])


@router.get("")
def list_history(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    search: str = Query("", max_length=200),
    days: Optional[int] = Query(None, ge=1, le=3650),
    language: str = Query("", max_length=20),
    status: Literal["", "done", "failed", "expired"] = "",
):
    result = history_service.list_for_client(
        client_id_from(request), limit, offset,
        search=search.strip(), days=days, language=language, status=status,
    )
    return {**result, "retention_days": settings.FILE_RETENTION_DAYS}


@router.get("/{translation_id}/download")
async def download(request: Request, translation_id: str,
                   file: Literal["translated", "original"] = "translated"):
    record = await run_in_threadpool(history_service.get_for_client, translation_id, client_id_from(request))
    if not record:
        raise HTTPException(status_code=404, detail="This translation is not in your history.")

    if file == "original":
        path, name, mime = record["original_path"], record["original_name"], ALLOWED_TYPES.get(record["original_type"])
    else:
        path, name, mime = record["output_path"], record["output_name"], record["output_mime"]

    data = None if record["files_deleted_at"] else await run_in_threadpool(file_store.read, path)
    if data is None:
        raise HTTPException(
            status_code=410,
            detail=f"This file is no longer available. Files are kept for {settings.FILE_RETENTION_DAYS} days.",
        )

    await run_in_threadpool(audit_service.log, "download", request, translation_id, file=file)
    return Response(
        content=data,
        media_type=mime or "application/octet-stream",
        headers={"Content-Disposition": content_disposition(name)},
    )


@router.delete("/{translation_id}")
async def delete_entry(request: Request, translation_id: str):
    if not await run_in_threadpool(history_service.hide, translation_id, client_id_from(request)):
        raise HTTPException(status_code=404, detail="This translation is not in your history.")
    await run_in_threadpool(audit_service.log, "history_delete", request, translation_id)
    return {"deleted": 1}


@router.delete("")
async def clear_history(request: Request):
    count = await run_in_threadpool(history_service.clear_for_client, client_id_from(request))
    await run_in_threadpool(audit_service.log, "history_clear", request, None, count=count)
    return {"deleted": count}

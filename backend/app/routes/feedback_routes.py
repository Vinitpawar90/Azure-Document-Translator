"""POST /api/feedback: store a feedback message (and optional screenshot) in the database."""
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool

from app.services.records import audit_service, feedback_service
from app.utils.client import client_id_from

router = APIRouter(tags=["feedback"])

PAGES = {"translate", "history", "usage", "help"}


@router.post("/feedback", status_code=201)
async def send_feedback(
    request: Request,
    message: str = Form(...),
    page: Optional[str] = Form(None),
    translation_id: Optional[str] = Form(None),
    screenshot: Optional[UploadFile] = File(None),
):
    message = message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Please describe your feedback.")
    if len(message) > feedback_service.MAX_MESSAGE_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"Feedback is too long (maximum {feedback_service.MAX_MESSAGE_CHARS} characters).",
        )

    image = None
    if screenshot is not None:
        image = await screenshot.read(feedback_service.MAX_SCREENSHOT_BYTES + 1)
        if len(image) > feedback_service.MAX_SCREENSHOT_BYTES:
            raise HTTPException(status_code=413, detail="The screenshot is too large (maximum 5 MB).")
        if image and not feedback_service.screenshot_extension(image):
            raise HTTPException(status_code=415, detail="The screenshot must be a PNG or JPEG image.")
        image = image or None

    # the translation the user was looking at: its files are kept with it, for whoever looks into it
    translation_id = (translation_id or "").strip()
    translation_id = translation_id if translation_id.isalnum() and len(translation_id) <= 64 else None

    feedback_id = await run_in_threadpool(
        feedback_service.save,
        message,
        page if page in PAGES else None,
        image,
        client_id_from(request),
        request.client.host if request.client else None,
        (request.headers.get("user-agent") or "")[:300] or None,
        translation_id,
    )
    await run_in_threadpool(audit_service.log, "feedback", request, translation_id,
                            feedback_id=feedback_id, screenshot=image is not None)
    return {"id": feedback_id}

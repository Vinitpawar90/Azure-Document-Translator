"""Usage page numbers for the calling browser (scoped by its X-Client-Id)."""
from typing import Optional

from fastapi import APIRouter, Query, Request
from fastapi.concurrency import run_in_threadpool

from app.config.settings import settings
from app.services import limits
from app.services.records import my_usage_service
from app.utils.client import client_id_from

router = APIRouter(prefix="/usage", tags=["usage"])


@router.get("")
async def my_usage(
    request: Request,
    month: Optional[str] = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    # Browser time zone in minutes east of UTC (India: 330), so days and months match the user's clock
    tz_offset: int = Query(0, ge=-14 * 60, le=14 * 60),
):
    month = month or my_usage_service.current_month(tz_offset)
    report = await run_in_threadpool(my_usage_service.for_client, client_id_from(request), month, tz_offset)
    return {**report, "monthly_page_limit": settings.MONTHLY_PAGE_LIMIT}


@router.get("/limit")
async def my_limit(request: Request):
    """How much of the monthly limit is used, as a percentage (the amount in ₹ is not sent)."""
    return await run_in_threadpool(limits.monthly_allowance, client_id_from(request))

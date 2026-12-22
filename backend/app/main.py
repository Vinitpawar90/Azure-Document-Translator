import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app.config.settings import settings
from app.database.db import close_pool, describe, init_db, is_ready
from app.models.schemas import HealthResponse
from app.routes import feedback_routes, history_routes, language_routes, translate_routes, usage_routes
from app.services import file_store, ocr, term_store
from app.services.history_service import delete_expired_files

logger = logging.getLogger("uvicorn.error")

CLEANUP_INTERVAL_SECONDS = 6 * 60 * 60


async def _cleanup_loop():
    """Delete saved files older than FILE_RETENTION_DAYS, now and every 6 hours."""
    while True:
        try:
            removed = await run_in_threadpool(delete_expired_files)
            if removed:
                logger.info("Deleted saved files of %d old translation(s)", removed)
        except Exception:
            logger.exception("Old-file cleanup failed")
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    missing = settings.missing_values()
    if missing:
        logger.warning("Azure Translator not configured. Missing in backend/.env: %s", ", ".join(missing))
    missing_docintel = settings.missing_docintel_values()
    if missing_docintel:
        logger.warning("Image translation needs Azure AI Document Intelligence. Missing in backend/.env: %s",
                       ", ".join(missing_docintel))

    init_db()
    logger.info("Database: %s", describe())
    term_store.enable()  # names and lines kept as they are, from the terms table too
    file_store.init()
    logger.info("Files: %s", file_store.describe())
    cleanup = asyncio.create_task(_cleanup_loop())
    yield
    cleanup.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await cleanup
    close_pool()


app = FastAPI(title="Azure Document Translator", version="1.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_ORIGIN],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", translate_routes.TRANSLATION_ID_HEADER, translate_routes.NOTICE_HEADER],
)

app.include_router(translate_routes.router, prefix="/api")
app.include_router(language_routes.router, prefix="/api")
app.include_router(history_routes.router, prefix="/api")
app.include_router(feedback_routes.router, prefix="/api")
app.include_router(usage_routes.router, prefix="/api")


@app.get("/api/health", response_model=HealthResponse)
def health():
    return HealthResponse(
        status="ok",
        azure_configured=not settings.missing_values(),
        document_intelligence_configured=ocr.is_configured(),
        database_ready=is_ready(),
    )

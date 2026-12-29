"""Saves original and translated files, and feedback screenshots.

Where: Azure Blob Storage when AZURE_STORAGE_CONNECTION_STRING is set (production: files
survive redeploys and are shared by every server), otherwise the local folder FILES_DIR
(development).

Files get fixed names (<translation id>/original.pdf, <translation id>/translated.pdf,
feedback/<id>.png), never the user's file name. The database stores these relative paths,
which are the same in both places, so files can be moved from one to the other.
"""
import logging
import shutil
from pathlib import Path
from typing import Optional

from app.config.settings import settings

logger = logging.getLogger("uvicorn.error")

_container = None  # Blob Storage container client, created on first use


def uses_blob_storage() -> bool:
    return bool(settings.AZURE_STORAGE_CONNECTION_STRING)


def describe() -> str:
    """Where files are kept (for the start-up log; no keys)."""
    if uses_blob_storage():
        return f"Azure Blob Storage, container '{settings.AZURE_STORAGE_CONTAINER}'"
    return f"local folder {settings.FILES_DIR}"


def init() -> None:
    """Make sure the folder or container exists (run at start)."""
    if uses_blob_storage():
        _blob_container()
    else:
        settings.FILES_DIR.mkdir(parents=True, exist_ok=True)


def save(translation_id: str, kind: str, extension: str, data: bytes) -> str:
    """Save one file and return its relative path. kind: 'original' | 'translated'."""
    return save_as(f"{translation_id}/{kind}{extension}", data)


def save_as(relative_path: str, data: bytes) -> str:
    """Save bytes under a relative path such as feedback/<id>.png and return the path."""
    if not _is_safe(relative_path):
        raise ValueError(f"Unsafe file path: {relative_path!r}")
    if uses_blob_storage():
        _blob_container().upload_blob(relative_path, data, overwrite=True)
    else:
        target = settings.FILES_DIR / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return relative_path


def read(relative_path: Optional[str]) -> Optional[bytes]:
    """The file's bytes, or None if it is missing."""
    if not _is_safe(relative_path):
        return None
    if uses_blob_storage():
        from azure.core.exceptions import ResourceNotFoundError
        try:
            return _blob_container().download_blob(relative_path).readall()
        except ResourceNotFoundError:
            return None
    path = settings.FILES_DIR / relative_path
    return path.read_bytes() if path.is_file() else None


def delete_all(translation_id: str) -> bool:
    """Delete every file of one translation. False when something could not be deleted (try again later)."""
    if not _is_safe(translation_id):
        return True
    try:
        if uses_blob_storage():
            container = _blob_container()
            for blob in container.list_blobs(name_starts_with=f"{translation_id}/"):
                container.delete_blob(blob.name)
        elif (settings.FILES_DIR / translation_id).is_dir():
            shutil.rmtree(settings.FILES_DIR / translation_id)
        return True
    except Exception:
        logger.warning("Could not delete the files of %s", translation_id, exc_info=True)
        return False


def delete(relative_path: str) -> bool:
    """Delete one file. False when it could not be deleted; a file already gone counts as deleted."""
    if not _is_safe(relative_path):
        return True
    try:
        if uses_blob_storage():
            from azure.core.exceptions import ResourceNotFoundError
            try:
                _blob_container().delete_blob(relative_path)
            except ResourceNotFoundError:
                pass
        else:
            (settings.FILES_DIR / relative_path).unlink(missing_ok=True)
        return True
    except Exception:
        logger.warning("Could not delete %s", relative_path, exc_info=True)
        return False


def _blob_container():
    global _container
    if _container is None:
        from azure.core.exceptions import ResourceExistsError
        from azure.storage.blob import BlobServiceClient

        service = BlobServiceClient.from_connection_string(settings.AZURE_STORAGE_CONNECTION_STRING)
        container = service.get_container_client(settings.AZURE_STORAGE_CONTAINER)
        # looked for first: asked to create a container that exists, Azure may answer 404, not "exists"
        if not container.exists():
            try:
                container.create_container()  # private: no public access
            except ResourceExistsError:
                pass  # another server created it just now
        _container = container
    return _container


def _is_safe(relative_path: Optional[str]) -> bool:
    """A plain relative path that cannot reach outside the files area."""
    if not relative_path or relative_path.startswith(("/", "\\")) or ":" in relative_path:
        return False
    parts = Path(relative_path.replace("\\", "/")).parts
    return all(part not in ("..", ".", "") for part in parts)

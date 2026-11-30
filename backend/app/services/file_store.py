"""Saves original and translated files under FILES_DIR/<translation id>/.

Files on disk get fixed names (original.pdf, translated.pdf), never the user's file name.
Paths stored in the database are relative to FILES_DIR, so the data folder can be moved.
"""
import shutil
from pathlib import Path
from typing import Optional

from app.config.settings import settings


def save(translation_id: str, kind: str, extension: str, data: bytes) -> str:
    """Save one file and return its path relative to FILES_DIR. kind: 'original' | 'translated'."""
    folder = settings.FILES_DIR / translation_id
    folder.mkdir(parents=True, exist_ok=True)
    relative = f"{translation_id}/{kind}{extension}"
    (settings.FILES_DIR / relative).write_bytes(data)
    return relative


def read(relative_path: Optional[str]) -> Optional[bytes]:
    path = _resolve(relative_path)
    return path.read_bytes() if path and path.is_file() else None


def delete_all(translation_id: str) -> None:
    folder = _resolve(translation_id)
    if folder and folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)


def _resolve(relative_path: Optional[str]) -> Optional[Path]:
    """Absolute path inside FILES_DIR, or None if the path would leave it."""
    if not relative_path:
        return None
    root = settings.FILES_DIR.resolve()
    path = (root / relative_path).resolve()
    return path if root in path.parents else None

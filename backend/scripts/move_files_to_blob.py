"""One-time copy of the saved files from the local folder (FILES_DIR) to Azure Blob Storage.

Run from the backend folder, after setting AZURE_STORAGE_CONNECTION_STRING in backend/.env:
    python scripts/move_files_to_blob.py

Every file keeps its relative path (<id>/original.pdf, feedback/<id>.png), which is what the
database stores, so nothing in the database changes. Files already in the container are
skipped, so running it twice is safe. The local files are NOT deleted: delete the folder
yourself once View and Download work.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from azure.core.exceptions import ResourceExistsError  # noqa: E402

from app.config.settings import settings  # noqa: E402
from app.services.records import file_store  # noqa: E402


def main() -> None:
    if not file_store.uses_blob_storage():
        sys.exit("Set AZURE_STORAGE_CONNECTION_STRING in backend/.env first.")
    root = settings.FILES_DIR
    if not root.is_dir():
        sys.exit(f"No local files folder at {root}: nothing to copy.")

    container = file_store._blob_container()
    files = [path for path in root.rglob("*") if path.is_file()]
    copied = skipped = 0
    for path in files:
        name = path.relative_to(root).as_posix()
        try:
            with path.open("rb") as data:
                container.upload_blob(name, data, overwrite=False)
            copied += 1
        except ResourceExistsError:
            skipped += 1
    print(f"{len(files)} local files: {copied} copied, {skipped} already in the container.")

    in_blob = {blob.name for blob in container.list_blobs()}
    missing = [p for p in files if p.relative_to(root).as_posix() not in in_blob]
    if missing:
        sys.exit(f"{len(missing)} files are not in the container, e.g. {missing[0]}")
    print(f"Checked: all {len(files)} files are in container '{settings.AZURE_STORAGE_CONTAINER}'.")
    print(f"The local copies are still in {root}; delete them once View and Download work.")


if __name__ == "__main__":
    main()

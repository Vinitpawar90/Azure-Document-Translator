"""Shared locks for libraries that are not safe to use from several threads at once."""
import threading

# PyMuPDF (used for PDF checks/conversion and for drawing translated images)
MUPDF_LOCK = threading.Lock()

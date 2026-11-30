"""Converts a Word document to PDF with the Microsoft Word installed on this machine.

Used to give PDF uploads a PDF result: PDF -> DOCX (pdf2docx) -> translated DOCX (Azure)
-> PDF (Word). Word renders Hindi, Marathi and other scripts with the right fonts.
Needs Windows with Microsoft Word installed; is_available() reports whether it can run.
"""
import os
import tempfile
import threading

from app.services.errors import ServiceError

try:
    import pythoncom
    import win32com.client
except ImportError:  # not Windows, or pywin32 not installed
    pythoncom = None

WD_EXPORT_FORMAT_PDF = 17
WD_DO_NOT_SAVE_CHANGES = 0

# Word automation is not thread-safe: convert one document at a time
_lock = threading.Lock()


def is_available() -> bool:
    return pythoncom is not None


def docx_to_pdf(docx_bytes: bytes) -> bytes:
    """Return the bytes of a PDF made from the Word document."""
    if not is_available():
        raise ServiceError("PDF output needs Microsoft Word on the server.", status_code=500)

    with _lock:
        pythoncom.CoInitialize()
        word = None
        try:
            with tempfile.TemporaryDirectory(prefix="translator-") as folder:
                source = os.path.join(folder, "translated.docx")
                target = os.path.join(folder, "translated.pdf")
                with open(source, "wb") as handle:
                    handle.write(docx_bytes)

                # A separate, hidden Word instance so the user's open documents are untouched
                word = win32com.client.DispatchEx("Word.Application")
                word.Visible = False
                word.DisplayAlerts = 0

                document = word.Documents.Open(
                    source, ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False
                )
                try:
                    document.ExportAsFixedFormat(target, WD_EXPORT_FORMAT_PDF)
                finally:
                    document.Close(WD_DO_NOT_SAVE_CHANGES)

                with open(target, "rb") as handle:
                    return handle.read()
        except ServiceError:
            raise
        except Exception as exc:  # COM errors from Word
            raise ServiceError(f"Could not create the translated PDF with Word: {exc}", status_code=500) from exc
        finally:
            if word is not None:
                try:
                    word.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()

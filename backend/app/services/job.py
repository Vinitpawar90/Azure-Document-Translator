"""The translation being worked on: has the user cancelled it, and what has Azure billed so far.

The route starts a Job for each request. Code deeper down (Azure calls, thread pools) finds it
without it being passed along. Outside a request (scripts, tests) there is no job, and every
function here does nothing.
"""
import threading
import time
from contextvars import ContextVar, copy_context
from typing import Callable, Optional


class Cancelled(BaseException):
    """The user cancelled. Not an Exception, so "never let this fail" handlers do not swallow it."""


class Job:
    def __init__(self):
        self.document_characters = 0  # accepted by Document Translation
        self.text_characters = 0      # accepted by Text Translation, second passes and markup included
        self.ocr_calls = 0            # pages and pictures read by Document Intelligence
        self._cancelled = threading.Event()
        self._lock = threading.Lock()

    def cancel(self) -> None:
        self._cancelled.set()

    def add(self, document_characters: int = 0, text_characters: int = 0, ocr_calls: int = 0) -> None:
        with self._lock:
            self.document_characters += document_characters
            self.text_characters += text_characters
            self.ocr_calls += ocr_calls


_current: ContextVar[Optional[Job]] = ContextVar("translation_job", default=None)


def start() -> Job:
    job = Job()
    _current.set(job)
    return job


def check() -> None:
    """Stop here if the user has cancelled."""
    job = _current.get()
    if job is not None and job._cancelled.is_set():
        raise Cancelled()


def wait(seconds: float) -> None:
    """Sleep, but stop at once if the user cancels."""
    job = _current.get()
    if job is None:
        time.sleep(seconds)
    elif job._cancelled.wait(seconds):
        raise Cancelled()


def billed(**counts: int) -> None:
    """Note what Azure has accepted, and so bills."""
    job = _current.get()
    if job is not None:
        job.add(**counts)


def for_threads(function: Callable) -> Callable:
    """The function, able to find the current job when a thread pool runs it."""
    context = copy_context()
    return lambda *args: context.copy().run(function, *args)

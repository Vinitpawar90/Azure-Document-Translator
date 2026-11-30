"""Fixes for pdf2docx, applied once when the PDF converter is imported.

Mirrored images: a PDF can draw an image flipped left-right (transform with a negative
determinant, e.g. (-w, 0, 0, h)). pdf2docx only understands rotations, so it reads that
flip as a 180° rotation and the picture comes out upside down. Here, mirrored images are
flipped back before pdf2docx rotates them, and their rotation is worked out from the
un-mirrored transform.
"""
import math

import numpy as np
import pymupdf
from pdf2docx.image.ImagesExtractor import ImagesExtractor

_applied = False


def apply() -> None:
    global _applied
    if _applied:
        return
    _applied = True

    original_extract = ImagesExtractor.extract_images
    original_recover = ImagesExtractor._recover_pixmap

    def get_image_rotation(matrix) -> int:
        if matrix is None:
            return 0
        try:
            a, b, c, d = matrix.a, matrix.b, matrix.c, matrix.d
        except AttributeError:
            return 0
        if a * d - b * c < 0:  # mirrored: rotation of the un-mirrored image
            a, b = -a, -b
        return int(round(math.degrees(math.atan2(b, a)) / 90) * 90 % 360)

    def extract_images(self, *args, **kwargs):
        self._mirrored_xrefs = _mirrored_xrefs(self._page)
        return original_extract(self, *args, **kwargs)

    def recover_pixmap(self, doc, item):
        pix = original_recover(doc, item)
        if item[0] in getattr(self, "_mirrored_xrefs", ()):
            pix = _flip_left_right(pix)
        return pix

    ImagesExtractor._get_image_rotation = staticmethod(get_image_rotation)
    ImagesExtractor.extract_images = extract_images
    ImagesExtractor._recover_pixmap = recover_pixmap  # now an instance method (called via self)


def _mirrored_xrefs(page) -> set:
    mirrored = set()
    for item in page.get_images(full=True):
        xref = item[0]
        try:
            placements = page.get_image_rects(xref, transform=True)
        except Exception:
            continue
        for _, matrix in placements:
            if matrix.a * matrix.d - matrix.b * matrix.c < 0:
                mirrored.add(xref)
                break
    return mirrored


def _flip_left_right(pix: pymupdf.Pixmap) -> pymupdf.Pixmap:
    pixels = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    flipped = np.ascontiguousarray(pixels[:, ::-1, :])
    return pymupdf.Pixmap(pix.colorspace, pix.width, pix.height, flipped.tobytes(), pix.alpha)

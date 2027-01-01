"""Estimated Azure cost of each translation (saved in the database, not shown in the UI)."""
from typing import Dict, Optional

import pymupdf

from app.database.db import DEFAULT_PRICES, get_connection
from app.utils.document_stats import CHARS_PER_PAGE, count_characters
from app.utils.file_validator import PDF_EXTENSION, is_image
from app.utils.locks import MUPDF_LOCK

CHARS_PER_PICTURE = 300  # a guess: the text is not known before OCR


def get_prices() -> Dict[str, float]:
    with get_connection() as conn:
        rows = conn.execute("SELECT key, value FROM settings WHERE key LIKE 'price_%'").fetchall()
    prices = {key: float(value) for key, (value, _) in DEFAULT_PRICES.items()}
    prices.update({row["key"]: float(row["value"]) for row in rows})
    return prices


def estimate_cost(document_characters: int = 0, text_characters: int = 0, ocr_calls: int = 0,
                  prices: Optional[Dict[str, float]] = None) -> float:
    """₹ cost, excluding GST.

    document_characters: sent to Document Translation (Word, PowerPoint, Excel, text files)
    text_characters:     sent to Text Translation (PDFs, images, scanned pages, second passes)
    ocr_calls:           Document Intelligence calls (one per image or scanned/damaged page)
    """
    prices = prices or get_prices()
    cost = document_characters * prices["price_document_per_million_chars"] / 1_000_000
    cost += text_characters * prices["price_text_per_million_chars"] / 1_000_000
    cost += ocr_calls * prices["price_ocr_per_thousand_images"] / 1000
    return round(cost, 4)


def estimate_file_cost(content: bytes, extension: str) -> float:
    """₹ cost of translating a file, excluding GST, worked out before anything is sent to Azure."""
    if is_image(extension):
        return estimate_cost(text_characters=CHARS_PER_PICTURE, ocr_calls=1)
    if extension != PDF_EXTENSION:
        return estimate_cost(document_characters=count_characters(content, extension))
    characters = scanned = 0
    try:
        with MUPDF_LOCK, pymupdf.open(stream=content, filetype="pdf") as pdf:
            for page in pdf:
                text = page.get_text().strip()
                characters += len(text)
                if not text and page.get_images(full=False):
                    scanned += 1
    except Exception:  # damaged or locked: the translation itself tells the user what is wrong
        return 0.0
    return estimate_cost(text_characters=characters + scanned * CHARS_PER_PAGE, ocr_calls=scanned)

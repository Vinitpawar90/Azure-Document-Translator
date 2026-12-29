"""Estimated Azure cost of each translation (saved in the database, not shown in the UI)."""
from typing import Dict, Optional

from app.database.db import DEFAULT_PRICES, get_connection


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

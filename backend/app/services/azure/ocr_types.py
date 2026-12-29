"""Result type shared by the OCR services."""
from dataclasses import dataclass
from typing import Tuple


@dataclass
class TextLine:
    """A line or a word of text found in an image."""
    text: str
    box: Tuple[float, float, float, float]  # x0, y0, x1, y1 in image pixels

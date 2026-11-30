"""Repairs Devanagari (Hindi, Marathi, ...) text read out of PDFs with a broken font map.

Some PDFs (often brochures made in design tools) display correctly but store the text
wrongly: vowel signs doubled ("बजााज" for "बजाज") and stray symbols inside words
("पॉलि6सी" for "पॉलिसी"). Translator receives that stored text, so the result is garbled
("policy6C").

Every rule here only DELETES characters. That lets the repair work on a whole paragraph
while the text stays split into its original formatted pieces (runs).
"""
import re
from typing import List, Tuple

DEV = "ऀ-ॿ"
CONSONANT = "क-हक़-य़"
# Dependent vowel signs, candrabindu, anusvara, visarga, nukta, halant
MARK = "ऀ-ःऺ-ॏॕ-ॗॢॣ"
# Glyphs the broken font map turns into letters, digits, symbols or control characters
JUNK = "[#<>:;·•·�\u0080-˿0-9A-Za-z\x00-\x08\x0b\x0c\x0e-\x1f]"
END_JUNK = "[:#<·�Ȭ\x00-\x08\x0b\x0c\x0e-\x1f]"

# Each rule deletes the text matched by its group "x"
_RULES = [
    # stray glyph wedged inside a word: "लि6ए" -> "लिए", "वि�त्त" -> "वित्त"
    re.compile(rf"(?<=[{DEV}])(?P<x>{JUNK}+)(?=[{DEV}])"),
    # a sign repeated: "ाा" -> "ा", "ंं" -> "ं"
    re.compile(rf"([{MARK}])(?P<x>\1+)"),
    # stray glyph after the i-sign at the end of a word: "राशि:" -> "राशि"
    re.compile(rf"(?<=ि)(?P<x>{END_JUNK}+)"),
    # replacement character right after any Devanagari letter
    re.compile(rf"(?<=[{DEV}])(?P<x>�+)"),
    # a vowel sign can never start a word: left over from a word split over two lines
    re.compile(rf"(?:^|(?<=\s))(?P<x>[{MARK}]+)"),
    # consonant doubled after a joined consonant: "दीर्घघ" -> "दीर्घ"
    re.compile(rf"्([{CONSONANT}])(?P<x>\1)"),
    # consonant doubled at the end of a word: "भुगतानन" -> "भुगतान"
    re.compile(rf"([{CONSONANT}])(?P<x>\1)(?=[\s,.;:।!?)\-]|$)"),
]

_DOUBLED_MARK = re.compile(rf"([{MARK}])\1")
_JUNK_IN_WORD = re.compile(rf"(?<=[{DEV}]){JUNK}(?=[{DEV}])")
_DEVANAGARI = re.compile(rf"[{DEV}]")


def damage_count(text: str) -> int:
    """Signs of a broken font map: doubled vowel signs and stray glyphs inside words.
    Neither occurs in correctly encoded text."""
    return len(_DOUBLED_MARK.findall(text)) + len(_JUNK_IN_WORD.findall(text))


def is_damaged(text: str) -> bool:
    letters = len(_DEVANAGARI.findall(text))
    if letters < 20:
        return False
    damage = damage_count(text)
    return damage >= 5 and damage / letters >= 0.005


def deletions(text: str) -> List[bool]:
    """For each character: True if the repair deletes it."""
    chars: List[Tuple[str, int]] = [(ch, i) for i, ch in enumerate(text)]
    deleted = [False] * len(text)
    for rule in _RULES:
        current = "".join(ch for ch, _ in chars)
        drop = set()
        for match in rule.finditer(current):
            drop.update(range(match.start("x"), match.end("x")))
        if drop:
            for position in drop:
                deleted[chars[position][1]] = True
            chars = [item for position, item in enumerate(chars) if position not in drop]
    return deleted


def repair(text: str) -> str:
    return "".join(ch for ch, gone in zip(text, deletions(text)) if not gone)


def repair_pieces(pieces: List[str]) -> List[str]:
    """Repair a paragraph split into pieces (runs); each piece keeps its surviving text."""
    deleted = deletions("".join(pieces))
    result, start = [], 0
    for piece in pieces:
        flags = deleted[start:start + len(piece)]
        result.append("".join(ch for ch, gone in zip(piece, flags) if not gone))
        start += len(piece)
    return result

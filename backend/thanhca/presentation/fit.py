"""Measures text the way PowerPoint lays it out, to choose font sizes and split long text.

The model: Arial advance widths (arial_metrics.json, measured from the real fonts),
character spacing added after every character, greedy wrapping at spaces (a word wider
than the line is broken), and a line height of LINE_HEIGHT x the font size. It was
checked against PowerPoint's own layout of the choir's lyric slides: the same line breaks
for every bold Arial text box, and a text height of exactly 1.2 x size per line
(see docs/PRESENTATIONS.md).

Rules (from the choir's requirements):
- Text is tried at the preferred size, then 2 pt smaller each time down to the minimum
  (80, 78, 76, 74, 72 pt). Text is never shrunk below the minimum.
- Text that does not fit at the minimum size is split into several slides, at the most
  natural place: a line break, then the end of a sentence, then a comma, then a space.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

# Single line spacing of Arial in PowerPoint, as a multiple of the font size.
LINE_HEIGHT = 1.2
# Share of the line width the model may fill. Justified lyrics wrap within a few points of
# the edge, so any larger margin would predict line breaks that PowerPoint does not make.
WIDTH_SAFETY = 0.999
HEIGHT_SAFETY = 1.0

_METRICS_FILE = Path(__file__).with_name("arial_metrics.json")
_SPACE = " "


@cache
def _metrics() -> dict[str, object]:
    return json.loads(_METRICS_FILE.read_text(encoding="utf-8"))


@cache
def _widths(italic: bool) -> tuple[dict[str, int], int, int]:
    metrics = _metrics()
    widths: dict[str, int] = metrics["boldItalic" if italic else "bold"]  # type: ignore[assignment]
    # Unknown characters count as wide as "o" (slightly wider than the average letter).
    return widths, widths["o"], int(metrics["unitsPerEm"])  # type: ignore[arg-type]


@dataclass(frozen=True)
class TextStyle:
    """What decides the size of the text: the font is always Arial Bold (italic for choruses)."""

    italic: bool = False
    # Extra space after every character, in points (negative = tighter, as in the choir's slides).
    char_spacing: float = 0.0


@dataclass(frozen=True)
class Area:
    """The space available for text inside a text box (after its inner margins), in points."""

    width: float
    height: float


def text_width(text: str, size: float, style: TextStyle) -> float:
    """Width in points of one line of text."""
    widths, fallback, units = _widths(style.italic)
    advance = sum(widths.get(char, fallback) for char in text)
    return advance * size / units + style.char_spacing * len(text)


def _break_word(word: str, size: float, style: TextStyle, width: float) -> list[str]:
    """A word wider than the line is broken between letters, as PowerPoint does."""
    pieces: list[str] = []
    current = ""
    for char in word:
        if current and text_width(current + char, size, style) > width:
            pieces.append(current)
            current = char
        else:
            current += char
    pieces.append(current)
    return pieces


def wrap(paragraph: str, size: float, style: TextStyle, width: float) -> list[str]:
    """The lines PowerPoint shows for one paragraph in a box of this width (greedy, at spaces)."""
    words = paragraph.split(_SPACE)
    lines: list[str] = []
    current = ""
    for word in words:
        if not word:
            continue
        candidate = f"{current} {word}" if current else word
        if text_width(candidate, size, style) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
        if text_width(word, size, style) <= width:
            current = word
        else:
            *full, current = _break_word(word, size, style, width)
            lines.extend(full)
    lines.append(current)
    return lines


def layout(text: str, size: float, style: TextStyle, width: float) -> list[str]:
    """All lines of a text (paragraphs separated by line breaks; an empty paragraph is one empty line)."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        lines.extend(wrap(paragraph, size, style, width * WIDTH_SAFETY))
    return lines


def line_height(size: float) -> float:
    return size * LINE_HEIGHT


def text_height(text: str, size: float, style: TextStyle, width: float) -> float:
    return len(layout(text, size, style, width)) * line_height(size)


def fits(text: str, size: float, style: TextStyle, area: Area) -> bool:
    return text_height(text, size, style, area.width) <= area.height * HEIGHT_SAFETY


def sizes(preferred: float, minimum: float, step: float = 2.0) -> list[float]:
    """80, 78, 76, 74, 72 for preferred 80 and minimum 72."""
    result: list[float] = []
    size = preferred
    while size >= minimum - 1e-9:
        result.append(round(size, 2))
        size -= step
    return result or [minimum]


def best_size(text: str, style: TextStyle, area: Area, preferred: float, minimum: float) -> float | None:
    """The largest allowed size at which the text fits, or None if it does not fit even at the minimum."""
    for size in sizes(preferred, minimum):
        if fits(text, size, style, area):
            return size
    return None


# --- Splitting ----------------------------------------------------------------------------

# How good a place is to end a slide, after each word: lower is better.
_BREAK_PARAGRAPH = 0
_BREAK_SENTENCE = 1
_BREAK_CLAUSE = 2
_BREAK_WORD = 3
_SENTENCE_END = re.compile(r"[.!?…]['\"”’)\]]*$")
_CLAUSE_END = re.compile(r"[,;:/–—-]['\"”’)\]]*$")


@dataclass(frozen=True)
class _Token:
    word: str  # "" for an empty line
    ends_paragraph: bool
    cost: int


def _tokens(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    paragraphs = text.split("\n")
    for paragraph in paragraphs:
        words = [word for word in paragraph.split(_SPACE) if word]
        if not words:
            tokens.append(_Token("", True, _BREAK_PARAGRAPH))
            continue
        for index, word in enumerate(words):
            last = index == len(words) - 1
            if last:
                cost = _BREAK_PARAGRAPH
            elif _SENTENCE_END.search(word):
                cost = _BREAK_SENTENCE
            elif _CLAUSE_END.search(word):
                cost = _BREAK_CLAUSE
            else:
                cost = _BREAK_WORD
            tokens.append(_Token(word, last, cost))
    return tokens


def _join(tokens: list[_Token]) -> str:
    paragraphs: list[str] = []
    current: list[str] = []
    for token in tokens:
        if token.word:
            current.append(token.word)
        if token.ends_paragraph:
            paragraphs.append(" ".join(current))
            current = []
    if current:
        paragraphs.append(" ".join(current))
    # Empty lines at the edges of a slide carry no meaning.
    while paragraphs and not paragraphs[0]:
        paragraphs.pop(0)
    while paragraphs and not paragraphs[-1]:
        paragraphs.pop()
    return "\n".join(paragraphs)


def _longest_fitting(tokens: list[_Token], start: int, size: float, style: TextStyle, area: Area) -> int:
    """The end (exclusive) of the longest run of tokens from start that fits on one slide."""
    low, high = start + 1, len(tokens)
    if not fits(_join(tokens[start:low]), size, style, area):
        return start + 1  # a single word always gets its own slide
    while low < high:
        middle = (low + high + 1) // 2
        if fits(_join(tokens[start:middle]), size, style, area):
            low = middle
        else:
            high = middle - 1
    return low


def _choose_break(tokens: list[_Token], start: int, end: int) -> int:
    """Where to end the slide within tokens[start:end]: the best break, but not in the first half."""
    if end >= len(tokens):
        return end
    best_end, best_cost = end, tokens[end - 1].cost
    halfway = start + (end - start + 1) // 2
    for position in range(end, halfway, -1):
        cost = tokens[position - 1].cost
        if cost < best_cost:
            best_end, best_cost = position, cost
            if cost == _BREAK_PARAGRAPH:
                break
    return best_end


def _split_at(tokens: list[_Token], size: float, style: TextStyle, areas: list[Area], limit: int) -> list[str] | None:
    chunks: list[str] = []
    start = 0
    while start < len(tokens):
        if len(chunks) >= limit:
            return None
        area = areas[min(len(chunks), len(areas) - 1)]
        end = _choose_break(tokens, start, _longest_fitting(tokens, start, size, style, area))
        chunk = _join(tokens[start:end])
        if chunk:
            chunks.append(chunk)
        start = end
    return chunks


@dataclass(frozen=True)
class FittedText:
    text: str
    size: float


def fit_text(
    text: str,
    style: TextStyle,
    area: Area,
    preferred: float,
    minimum: float,
    *,
    next_area: Area | None = None,
    max_slides: int = 20,
) -> list[FittedText]:
    """One or more slides for the text: as few slides as possible, then the largest font size.

    `area` is the space on the first slide and `next_area` (if different) the space on the
    following ones (the first slide of a section has a heading).
    """
    single = best_size(text, style, area, preferred, minimum)
    if single is not None:
        return [FittedText(text, single)]
    tokens = _tokens(text)
    areas = [area, next_area or area]
    for count in range(2, max_slides + 1):
        for size in sizes(preferred, minimum):
            chunks = _split_at(tokens, size, style, areas, count)
            if chunks is not None:
                # Each slide then gets the largest size at which it fits (never below `size`).
                result = []
                for index, chunk in enumerate(chunks):
                    chunk_area = areas[min(index, 1)]
                    result.append(FittedText(chunk, best_size(chunk, style, chunk_area, preferred, size) or size))
                return result
    # Pathological input (one enormous word): give up splitting, keep the minimum size.
    return [FittedText(chunk, minimum) for chunk in _split_at(tokens, minimum, style, areas, 10_000) or [text]]

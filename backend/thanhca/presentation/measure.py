"""How a song's lyric slides will come out in the weekly decks, for the lyrics editor's hints.

Each slide is laid out with the generator's own functions (render.layout_text) for every
template, so a hint ("fits at 80 pt", "will be split into 2 slides") is exactly what
"Tạo PowerPoint" will produce. The first slide of the song also carries the section heading
("HIỆP LỄ: ĐỂ CHÚA ĐẾN"), which leaves less room; as the editor does not know where the song
will be sung, it is measured under each section's heading and the least room is reported.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from ..text import clean_lyrics
from .render import layout_text, lyric_style, lyric_text, song_heading
from .templates import TEMPLATES
from .templates.base import SONG_SECTIONS, PresentationTemplate

# Beyond these the lyrics cannot be saved anyway (services/lyrics.py); they get no hint.
MAX_BLOCKS = 31
MAX_SLIDES_PER_BLOCK = 30
MAX_SLIDE_CHARS = 1000
MAX_SLIDE_LINES = 12
# A song measures in milliseconds; a pathological one (hundreds of long slides) would take
# far longer, so measuring stops after this many seconds and the rest gets no hint.
TIME_BUDGET = 1.5


@dataclass(frozen=True)
class SlideFit:
    block_id: str
    index: int
    # Font size in points (of the smallest part, when the slide is split).
    size: float
    # How many projected slides this lyric slide becomes: 1 when it fits.
    parts: int


def _first_slide(blocks: dict[str, dict[str, Any]], sequence: list[str]) -> tuple[str, int] | None:
    """The slide that opens the song (it carries the section heading)."""
    for block_id in sequence:
        if blocks.get(block_id, {}).get("slides"):
            return block_id, 0
    return None


def _measurable(text: str) -> bool:
    return bool(text) and len(text) <= MAX_SLIDE_CHARS and text.count("\n") < MAX_SLIDE_LINES


def measure_lyrics(
    lyrics: dict[str, Any],
    sequence: list[str],
    title: str,
    templates: Iterable[PresentationTemplate] = TEMPLATES.values(),
    *,
    budget: float = TIME_BUDGET,
) -> list[SlideFit]:
    """The worst case over the templates (most parts, then smallest size) for every slide."""
    templates = list(templates)
    chorus = lyrics.get("chorus")
    ordered = [*(lyrics.get("verses") or []), *([chorus] if chorus else [])][:MAX_BLOCKS]
    blocks = {block["id"]: block for block in ordered}
    first = _first_slide(blocks, sequence)
    headings = list(dict.fromkeys(song_heading(section, title) for section in SONG_SECTIONS))
    deadline = time.perf_counter() + budget
    # The same text (a repeated slide, the same label) is laid out only once.
    measured: dict[tuple[str, str | None, str, bool], tuple[int, float]] = {}

    results: list[SlideFit] = []
    for block in ordered:
        is_chorus = chorus is not None and block is chorus
        for index, raw in enumerate((block.get("slides") or [])[:MAX_SLIDES_PER_BLOCK]):
            text = clean_lyrics(raw)
            if not _measurable(text):
                continue
            if time.perf_counter() > deadline:
                return results
            worst: tuple[int, float] | None = None
            for template in templates:
                shown = lyric_text(template, text, block.get("label") or "", index == 0)
                style = lyric_style(template, is_chorus)
                for heading in headings if first == (block["id"], index) else [None]:
                    key = (template.id, heading, shown, style.italic)
                    if key not in measured:
                        parts = layout_text(template, heading, shown, style).parts
                        measured[key] = (len(parts), min(part.size for part in parts))
                    candidate = measured[key]
                    if worst is None or (candidate[0], -candidate[1]) > (worst[0], -worst[1]):
                        worst = candidate
            if worst is not None:
                results.append(SlideFit(block["id"], index, size=worst[1], parts=worst[0]))
    return results

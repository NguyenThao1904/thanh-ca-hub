"""The content of one week's decks, independent of the template.

It is built once from the database (songs, Đáp ca, Alleluia) and then rendered with each
template, so "Tạo cả 2" loads the songs only once. Nothing here decides the order of a
song: the slides follow the song's stored presentation sequence exactly, repeated choruses
included.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .liturgy import LiturgicalWeek


@dataclass(frozen=True)
class LyricSlide:
    text: str
    # "1", "2", "ĐK", or "" (no label).
    label: str
    chorus: bool
    # The first slide of this verse or chorus in the sequence (where its label is always shown).
    first_of_block: bool
    block_id: str
    # Position of the slide in its verse or chorus, from 1.
    number_in_block: int


@dataclass(frozen=True)
class SongContent:
    section: str
    song_id: int
    title: str
    location: str
    slides: tuple[LyricSlide, ...]


@dataclass(frozen=True)
class WeeklyContent:
    # The songs of each section in the order they are sung (several only at Hiệp lễ).
    songs: dict[str, tuple[SongContent, ...]]
    psalm_reference: str
    psalm_text: str
    alleluia_text: str
    # The week chosen in the form, for the first slide's title.
    week: LiturgicalWeek = field(default_factory=LiturgicalWeek)


def resolve_slides(lyrics: dict[str, Any], sequence: list[str]) -> list[LyricSlide]:
    """Every slide of every block named in the sequence, in that order."""
    blocks: dict[str, tuple[dict[str, Any], bool]] = {
        verse["id"]: (verse, False) for verse in lyrics.get("verses") or []
    }
    chorus = lyrics.get("chorus")
    if chorus:
        blocks[chorus["id"]] = (chorus, True)
    slides: list[LyricSlide] = []
    for block_id in sequence:
        if block_id not in blocks:
            continue
        block, is_chorus = blocks[block_id]
        for index, text in enumerate(block.get("slides") or []):
            slides.append(
                LyricSlide(
                    text=text,
                    label=(block.get("label") or "").strip(),
                    chorus=is_chorus,
                    first_of_block=index == 0,
                    block_id=block_id,
                    number_in_block=index + 1,
                )
            )
    return slides


# "Alleluia", "Alleluia!", "ALLELUIA." ... typed at the start or the end of the verse.
_ALLELUIA_AT_START = re.compile(r"^(?:\s*\ballel[uú]ia\b[\s!.,;:]*)+", re.IGNORECASE)
_ALLELUIA_AT_END = re.compile(r"(?:[\s,;:]*\ballel[uú]ia\b[!.]*)+\s*$", re.IGNORECASE)


def framed_alleluia(text: str, opening: str, closing: str) -> str:
    """The text of the Alleluia slide: the verse typed for the week between the template's
    opening ("Alleluia! Alleluia!") and closing ("Alleluia!"), on its first and last line. The
    Alleluias typed at either end are left out first, so a verse typed with them (as before they
    were added) does not get them twice."""
    verse = text.strip()
    if opening:
        verse = _ALLELUIA_AT_START.sub("", verse)
    if closing:
        verse = _ALLELUIA_AT_END.sub("", verse)
    return " ".join(part for part in (opening, verse.strip(), closing) if part)


def label_prefix(label: str) -> str:
    """How a label starts a slide: verse numbers as "1. ", other labels as "ĐK: " or "Kết: "."""
    label = label.strip()
    if not label:
        return ""
    return f"{label}. " if label.isdigit() else f"{label}: "

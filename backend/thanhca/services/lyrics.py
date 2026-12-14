"""Presentation lyrics of a song: the rules, saving and clearing.

A song's lyrics are verses and an optional chorus, each a list of slides, plus the order in
which they are sung (docs/PRESENTATIONS.md, section 3). Errors are reported per slide with
field names the editor knows: "verse_2.slides.0", "chorus.label", "presentationSequence".
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from .. import audit
from ..errors import AppError
from ..location import song_label
from ..models import Song, User, utcnow
from ..presentation.measure import measure_lyrics
from ..presentation.templates import TEMPLATES
from ..schemas import LyricsBlockInput, LyricsFit, LyricsFitInput, LyricsInput, SlideFitOut
from ..text import clean_line, clean_lyrics
from .songs import load_song

MAX_VERSES = 30
MAX_SLIDES_PER_BLOCK = 30
MAX_SLIDE_CHARS = 1000
MAX_SLIDE_LINES = 12
MAX_LABEL = 20
MAX_SEQUENCE = 60
MAX_TOTAL_SLIDES = 200
CHORUS_ID = "chorus"
VERSE_ID = re.compile(r"verse_[1-9][0-9]{0,2}")


def clean_label(value: str) -> str:
    """ "1." -> "1", "ĐK:" -> "ĐK": the punctuation is added when the label is shown."""
    return clean_line(clean_lyrics(value)).rstrip(" .:")


class _Errors(dict[str, str]):
    def add(self, field: str, key: str) -> None:
        self.setdefault(field, key)


def _clean_block(block: LyricsBlockInput, block_id: str, errors: _Errors) -> dict[str, Any]:
    label = clean_label(block.label)
    if len(label) > MAX_LABEL:
        errors.add(f"{block_id}.label", "errors.labelTooLong")
    if not block.slides:
        errors.add(block_id, "errors.slidesRequired")
    elif len(block.slides) > MAX_SLIDES_PER_BLOCK:
        errors.add(block_id, "errors.tooManySlides")
    slides: list[str] = []
    for index, raw in enumerate(block.slides[:MAX_SLIDES_PER_BLOCK]):
        text = clean_lyrics(raw)
        if not text:
            errors.add(f"{block_id}.slides.{index}", "errors.slideEmpty")
        elif len(text) > MAX_SLIDE_CHARS or text.count("\n") >= MAX_SLIDE_LINES:
            errors.add(f"{block_id}.slides.{index}", "errors.slideTooLong")
        slides.append(text)
    return {"id": block_id, "label": label, "slides": slides}


def validate_lyrics(values: LyricsInput) -> tuple[dict[str, Any], list[str]]:
    """The cleaned lyrics and sequence, or AppError(422) with an error per field."""
    errors = _Errors()
    if len(values.lyrics.verses) > MAX_VERSES:
        errors.add("lyrics", "errors.tooManyVerses")
    verses: list[dict[str, Any]] = []
    for verse in values.lyrics.verses[:MAX_VERSES]:
        if not VERSE_ID.fullmatch(verse.id) or any(other["id"] == verse.id for other in verses):
            # The editor always sends valid, unique ids: anything else is not a person's mistake.
            raise AppError(422, "errors.invalidInput")
        verses.append(_clean_block(verse, verse.id, errors))
    chorus = _clean_block(values.lyrics.chorus, CHORUS_ID, errors) if values.lyrics.chorus is not None else None
    if not verses and chorus is None:
        errors.add("lyrics", "errors.lyricsEmpty")

    slide_counts = {block["id"]: len(block["slides"]) for block in [*verses, *([chorus] if chorus else [])]}
    sequence = [item.strip() for item in values.presentation_sequence]
    if not sequence:
        errors.add("presentationSequence", "errors.sequenceEmpty")
    elif len(sequence) > MAX_SEQUENCE:
        errors.add("presentationSequence", "errors.sequenceTooLong")
    elif any(item not in slide_counts for item in sequence):
        errors.add("presentationSequence", "errors.sequenceUnknownBlock")
    elif sum(slide_counts[item] for item in sequence) > MAX_TOTAL_SLIDES:
        errors.add("presentationSequence", "errors.tooManyPresentationSlides")

    if errors:
        raise AppError(422, "errors.invalidInput", field_errors=dict(errors))
    return {"verses": verses, "chorus": chorus}, sequence


def measure(values: LyricsFitInput) -> LyricsFit:
    """Font size and splitting of every slide as the lyrics stand in the editor (not saved).
    Unlike saving, nothing is refused: slides that could not be saved simply get no hint."""

    def block(value: LyricsBlockInput) -> dict[str, Any]:
        return {"id": value.id, "label": clean_label(value.label), "slides": list(value.slides)}

    lyrics = {
        "verses": [block(verse) for verse in values.lyrics.verses[:MAX_VERSES]],
        "chorus": block(values.lyrics.chorus) if values.lyrics.chorus is not None else None,
    }
    title = clean_line(clean_lyrics(values.title))
    slides = measure_lyrics(lyrics, [item.strip() for item in values.presentation_sequence], title)
    styles = [template.lyrics for template in TEMPLATES.values()]
    return LyricsFit(
        preferred_size=max(style.size for style in styles),
        minimum_size=min(style.minimum for style in styles),
        slides=[
            SlideFitOut(block_id=slide.block_id, index=slide.index, size=slide.size, parts=slide.parts)
            for slide in slides
        ],
    )


def _summary(lyrics: dict[str, Any], sequence: list[str]) -> dict[str, Any]:
    """What the activity log shows: the order as labels ("ĐK, 1, ĐK") and the number of slides."""
    blocks = {block["id"]: block for block in [*lyrics["verses"], *([lyrics["chorus"]] if lyrics["chorus"] else [])]}
    order = [blocks[item]["label"] or "—" for item in sequence if item in blocks]
    slides = sum(len(blocks[item]["slides"]) for item in sequence if item in blocks)
    return {"sequence": ", ".join(order), "verses": len(lyrics["verses"]), "slides": slides}


def _label(song: Song) -> str:
    return song_label(song.category.code, song.binder_number, song.page_number, song.title)


def save_lyrics(db: Session, actor: User, song_id: int, values: LyricsInput) -> Song:
    lyrics, sequence = validate_lyrics(values)
    song = load_song(db, song_id, lock=True)
    if song.lyrics == lyrics and song.presentation_sequence == sequence:
        db.rollback()
        return load_song(db, song_id)
    had_lyrics = song.lyrics is not None
    song.lyrics = lyrics
    song.presentation_sequence = sequence
    song.updated_at = utcnow()
    song.updated_by = actor.id
    audit.record(
        db,
        actor,
        "song.lyrics_updated" if had_lyrics else "song.lyrics_added",
        "song",
        song.id,
        song_id=song.id,
        summary=_label(song),
        details=_summary(lyrics, sequence),
    )
    db.commit()
    return load_song(db, song_id)


def clear_lyrics(db: Session, actor: User, song_id: int) -> Song:
    song = load_song(db, song_id, lock=True)
    if song.lyrics is None and song.presentation_sequence is None:
        db.rollback()
        return load_song(db, song_id)
    song.lyrics = None
    song.presentation_sequence = None
    song.updated_at = utcnow()
    song.updated_by = actor.id
    audit.record(db, actor, "song.lyrics_cleared", "song", song.id, song_id=song.id, summary=_label(song))
    db.commit()
    return load_song(db, song_id)

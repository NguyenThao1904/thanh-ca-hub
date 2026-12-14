"""Importing the song catalogue: `thanhca import-catalog`.

Two sources:

1. The choir's catalogue spreadsheet ("TỔNG DANH MỤC"), saved as CSV UTF-8, with the columns
   Tên bài, Câu đầu, Dùng trong lễ, Thư mục, Thư mục.Trang, Tác giả, Ghi chú (others are ignored).
   It has one row per song *and use*: a psalm sung at several Masses has one row per Mass, all at
   the same location, and an export may repeat whole sections. Rows are therefore grouped by
   location. Rows with the same title become one song, with the Masses listed in its notes. A
   location that holds different songs, a location that cannot be read and an unknown category
   code are skipped and reported, so the spreadsheet can be corrected and the import run again.
   A page with a letter ("ĐC-1.29B", the back of sheet 29) is the same location as the page.

2. A folder of old one-song PowerPoint files, matched to the songs by file name: "Bai ca bac ai -
   Minh Tam.pptx" is the song "Bài ca bác ái" by Minh Tâm. Their lyrics are read with the same rules
   as the import in the song form (docs/PRESENTATIONS.md, section 4), but nothing is reviewed first:
   the parser's warnings are listed in the report so an admin can check those songs in the lyrics
   editor. Songs that already have lyrics are never changed.

Nothing is written to the change history: like sample data, a bulk load is not an edit.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..errors import AppError
from ..files import MAX_IMPORT_BYTES
from ..location import format_location
from ..models import (
    MAX_BINDERS,
    MAX_PAGE,
    Attachment,
    AuditLog,
    Category,
    PresentationGeneration,
    Song,
    WeeklyPresentation,
    utcnow,
)
from ..presentation.legacy import LegacyFileError, read_legacy_deck
from ..schemas import LyricsInput, SongInput
from ..text import clean_line, fold
from .lyrics import validate_lyrics


class CatalogError(Exception):
    """The catalogue file cannot be used at all (the message says why)."""


# Old and new spelling: "hy vọng" / "hi vọng", "tỵ" / "tị" (not "hay" / "hai": a vowel before the y).
_SPELLING_Y = re.compile(r"\b([bcdghklmnpqrstvx]+)y\b")


def title_key(text: str | None) -> str:
    """A title for comparison: "Bài ca bác ái", "BÀI CA BÁC ÁI!" and "bai-ca-bac-ai" are the same,
    and so are "Niềm hy vọng" and "Niềm hi vọng"."""
    return _SPELLING_Y.sub(r"\1i", re.sub(r"[^0-9a-z]+", " ", fold(text)).strip())


def _distinct(values: Iterable[str]) -> list[str]:
    """Non-empty values in order, without repeats that differ only in case or accents."""
    seen: set[str] = set()
    kept: list[str] = []
    for value in values:
        key = fold(value)
        if value and key not in seen:
            seen.add(key)
            kept.append(value)
    return kept


# --- The spreadsheet ------------------------------------------------------------------------

# Column -> accepted headers, compared with title_key ("Thư mục.Trang" -> "thu muc trang").
COLUMNS = {
    "title": ("ten bai", "ten bai hat"),
    "first_sentence": ("cau dau",),
    "use": ("dung trong le",),
    "location": ("thu muc trang", "vi tri"),
    "composer": ("tac gia",),
    "note": ("ghi chu",),
}
REQUIRED_COLUMNS = ("title", "location")
# "NL-1.04", "ĐC-3.2", "ĐC-1.29B" (the back of a sheet: same location).
LOCATION = re.compile(r"([^\W\d_]{1,6})\s*-\s*(\d{1,3})\s*\.\s*(\d{1,4})\s*([^\W\d_])?")
USES_PREFIX = "Dùng trong lễ: "


@dataclass(frozen=True)
class CatalogRow:
    row: int  # as in the spreadsheet: the header is row 1
    title: str
    location: str  # as written
    first_sentence: str = ""
    use: str = ""
    composer: str = ""
    note: str = ""


def read_catalog(data: bytes) -> list[CatalogRow]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CatalogError(
            "The file is not UTF-8 text. In Excel use Save As > 'CSV UTF-8 (Comma delimited)'."
        ) from None
    records = list(csv.reader(io.StringIO(text, newline="")))
    if not records:
        raise CatalogError("The file is empty.")
    headers = [title_key(header) for header in records[0]]
    columns: dict[str, int] = {}
    for name, accepted in COLUMNS.items():
        index = next((i for i, header in enumerate(headers) if header in accepted), None)
        if index is not None:
            columns[name] = index
    missing = [COLUMNS[name][0] for name in REQUIRED_COLUMNS if name not in columns]
    if missing:
        raise CatalogError(f"Missing column(s): {', '.join(missing)}. The first row must hold the column names.")

    rows: list[CatalogRow] = []
    for number, record in enumerate(records[1:], start=2):

        def cell(name: str, record: list[str] = record) -> str:
            index = columns.get(name)
            return clean_line(record[index]) if index is not None and index < len(record) else ""

        values = {name: cell(name) for name in COLUMNS}
        if any(values.values()):
            rows.append(CatalogRow(row=number, **values))
    return rows


@dataclass
class Skipped:
    """Rows that were not imported, grouped by location and reason."""

    location: str
    reason: str
    rows: list[CatalogRow] = field(default_factory=list)

    @property
    def titles(self) -> list[str]:
        return _distinct(row.title for row in self.rows)

    @property
    def written_locations(self) -> list[str]:
        return _distinct(row.location for row in self.rows)


@dataclass
class _Planned:
    category: Category
    binder: int
    page: int
    rows: list[CatalogRow]
    values: SongInput | None = None

    @property
    def location(self) -> str:
        return format_location(self.category.code, self.binder, self.page)


def _song_values(planned: _Planned) -> SongInput:
    rows = planned.rows
    uses = _distinct(row.use for row in rows)
    notes = ([USES_PREFIX + "; ".join(uses)] if uses else []) + _distinct(row.note for row in rows)
    return SongInput.model_validate(
        {
            "category_id": planned.category.id,
            "binder_number": planned.binder,
            "page_number": planned.page,
            "title": rows[0].title,
            "composer": next((row.composer for row in rows if row.composer), None),
            "first_sentence": next((row.first_sentence for row in rows if row.first_sentence), None),
            "notes": "\n".join(notes) or None,
        }
    )


def _plan(db: Session, rows: list[CatalogRow]) -> tuple[list[_Planned], list[Skipped]]:
    categories = {category.code_key: category for category in db.scalars(select(Category))}
    taken = {(song.category_id, song.binder_number, song.page_number): song.title for song in db.scalars(select(Song))}
    skipped: dict[tuple[str, str], Skipped] = {}

    def skip(location: str, reason: str, rows: Iterable[CatalogRow]) -> None:
        skipped.setdefault((location, reason), Skipped(location, reason)).rows.extend(rows)

    groups: dict[tuple[int, int, int], _Planned] = {}
    for row in rows:
        match = LOCATION.fullmatch(row.location)
        if not row.title:
            skip(row.location or "—", "no title", [row])
        elif match is None:
            skip(row.location or "—", "location is not in the form CODE-BINDER.PAGE (e.g. NL-1.04)", [row])
        elif (category := categories.get(fold(match[1]))) is None:
            skip(row.location, f"no category with the code {match[1]}", [row])
        elif not (1 <= int(match[2]) <= MAX_BINDERS and 1 <= int(match[3]) <= MAX_PAGE):
            skip(row.location, f"binder must be 1-{MAX_BINDERS} and page 1-{MAX_PAGE}", [row])
        else:
            binder, page = int(match[2]), int(match[3])
            groups.setdefault((category.id, binder, page), _Planned(category, binder, page, [])).rows.append(row)

    planned: list[_Planned] = []
    for key, group in groups.items():
        if len({title_key(row.title) for row in group.rows}) > 1:
            skip(group.location, "different songs at one location", group.rows)
        elif key in taken:
            skip(group.location, f"location already holds the song {taken[key]!r}", group.rows)
        else:
            try:
                group.values = _song_values(group)
            except ValidationError as error:
                problems = ", ".join(f"{'.'.join(map(str, item['loc']))}: {item['type']}" for item in error.errors())
                skip(group.location, f"not valid ({problems})", group.rows)
                continue
            planned.append(group)
    return planned, list(skipped.values())


# --- Lyrics from PowerPoint files -----------------------------------------------------------

LYRICS_SUFFIXES = (".pptx", ".pptm", ".ppt")
# Parts of a file name that are not the title: "[Autosaved]", "16-9".
_NAME_NOISE = re.compile(r"\[[^\]]*\]|\b(?:16|4)\s*[-x:]\s*(?:9|3)\b", re.IGNORECASE)
# Where credits start: "Bai ca bac ai - Minh Tam", "Dang len Chua_Nguyen Duy", "Loi thieng (NHC)".
_CREDITS = re.compile(r"\s+-\s*|\s*-\s+|_|\(")
_TRAILING_NUMBER = re.compile(r"\s*[0-9]+$")
# Words before a name that are not part of it: "Lm. Nguyễn Duy", "Sr. Hoàng Phương", "JB. Phạm Quốc Huân".
_HONORIFICS = {"lm", "sr", "fr", "tu", "nhac", "thay", "cha", "loi", "ts", "nt", "jb", "gb"}
# Warnings that need no check: the title slide or empty slides were simply left out.
_HARMLESS = {"warnings.titleSlideSkipped", "warnings.emptySlidesSkipped", "warnings.hiddenSlidesSkipped"}
WARNING_TEXT = {
    "warnings.chorusDiffers": "the chorus is not the same every time",
    "warnings.verseDiffers": "a verse is not the same every time",
    "warnings.noLabels": "no labels (1., ĐK:): everything is one verse",
    "warnings.unlabeledStart": "the first slides have no label",
    "warnings.severalSongs": "several songs in the file",
    "warnings.extraChorus": "a second chorus became a verse",
}
ERROR_TEXT = {
    "errors.pptxOldFormat": "old .ppt format (or password): open it in PowerPoint and save as .pptx",
    "errors.pptxNoLyrics": "no lyrics found",
    "errors.pptxType": "not a PowerPoint file",
    "errors.pptxInvalid": "damaged file",
    "errors.pptxTooManySlides": "too many slides",
}


def _person_words(text: str | None) -> list[str]:
    return [word for word in title_key(text).split() if word not in _HONORIFICS]


def _contains(words: list[str], part: list[str]) -> bool:
    return any(words[i : i + len(part)] == part for i in range(len(words) - len(part) + 1))


def credit_matches(credit: str, composer: str | None) -> bool:
    """Whether the credit in a file name names the composer: "Minh Tam", "Lm. Nguyen Duy", or the
    initials ("DCH" for Đinh Công Huỳnh, "NHC&VX" for two composers)."""
    credit_words, composer_words = _person_words(credit), _person_words(composer)
    if not credit_words or not composer_words:
        return False
    if _contains(composer_words, credit_words) or _contains(credit_words, composer_words):
        return True
    initials = "".join(word[0] for word in composer_words)
    return len(initials) >= 2 and initials in credit_words


@dataclass(frozen=True)
class LyricsFile:
    path: Path
    key: str  # the whole name: "bai ca bac ai minh tam"
    title: str  # before the credits: "bai ca bac ai"
    credit: str  # "minh tam"
    noisy: bool  # the name had "[Autosaved]" or "16-9" in it

    @classmethod
    def from_path(cls, path: Path) -> LyricsFile:
        stem = _NAME_NOISE.sub(" ", path.stem)
        title, _, credit = _CREDITS.sub("\0", stem, count=1).partition("\0")
        return cls(path, title_key(stem), title_key(title), title_key(credit), stem.strip() != path.stem.strip())


def lyrics_files(folder: Path) -> list[LyricsFile]:
    return [
        LyricsFile.from_path(path)
        for path in sorted(folder.iterdir(), key=lambda path: path.name.lower())
        if path.is_file() and path.suffix.lower() in LYRICS_SUFFIXES and not path.name.startswith("~$")
    ]


def compact(key: str) -> str:
    """Spaces do not count when titles are compared: "Can vê chiều buồn" is "Canve chieu buon"."""
    return key.replace(" ", "")


# How closely a file name matched a title (lower is better). See match_file.
WHOLE_NAME, CREDITED, UNCREDITED, WITHOUT_NUMBER, NO_MATCH = range(5)


def match_file(file: LyricsFile, by_title: dict[str, list[Song]]) -> tuple[list[Song], int]:
    """The songs a file is named after (`by_title` is keyed by compact title keys), and how closely:

    - WHOLE_NAME: the name is the title ("Bai ca bac ai.pptx");
    - CREDITED: the title, then the song's composer ("Bai ca bac ai - Minh Tam", "Nguyen dang len
      Chua PQH");
    - UNCREDITED: the title, then something else ("Nao ta hay vui mung (full)"), only for songs
      whose composer is unknown: a file credited to another composer is another setting;
    - WITHOUT_NUMBER: the title and a number ("Tam tinh be nho1", "Mau chien bo 2").
    """
    if songs := by_title.get(compact(file.key)):
        return songs, WHOLE_NAME
    head, _, last = file.key.rpartition(" ")
    for title, credit in ((file.title, file.credit), (head, last)):
        songs = by_title.get(compact(title), []) if credit else []
        if credited := [song for song in songs if credit_matches(credit, song.composer)]:
            return credited, CREDITED
    if file.credit and (songs := [song for song in by_title.get(compact(file.title), []) if not song.composer]):
        return songs, UNCREDITED
    bare = _TRAILING_NUMBER.sub("", file.key)
    if bare != file.key and (songs := by_title.get(compact(bare))):
        return songs, WITHOUT_NUMBER
    return [], NO_MATCH


@dataclass
class _Parsed:
    lyrics: dict[str, Any] | None = None
    sequence: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


def read_lyrics(file: LyricsFile, title: str) -> _Parsed:
    try:
        if file.path.stat().st_size > MAX_IMPORT_BYTES:
            return _Parsed(error="larger than 40 MB")
        deck = read_legacy_deck(file.path.read_bytes(), title, file.path.name)
    except LegacyFileError as error:
        return _Parsed(error=ERROR_TEXT.get(error.key, error.key))
    except Exception as error:  # a batch run reports a broken file instead of stopping
        return _Parsed(error=f"could not be read ({type(error).__name__})")
    segment = deck.segments[deck.suggested]
    try:
        lyrics, sequence = validate_lyrics(
            LyricsInput.model_validate({"lyrics": segment.lyrics, "presentationSequence": segment.sequence})
        )
    except (AppError, ValidationError):
        return _Parsed(error="the lyrics do not pass the editor's checks (too long or too many slides)")
    keys = [warning["key"] for warning in [*deck.warnings, *segment.warnings]]
    warnings = _distinct(WARNING_TEXT.get(key, key) for key in keys if key not in _HARMLESS)
    return _Parsed(lyrics, sequence, warnings)


@dataclass
class LyricsImported:
    song: str  # "CN-1.02 · Biến đổi đời con"
    file: str
    warnings: list[str]
    alternatives: list[str]  # other files named after the song, not used


@dataclass
class LyricsReport:
    imported: list[LyricsImported] = field(default_factory=list)
    failed: list[tuple[str, str, str]] = field(default_factory=list)  # song, file, reason
    ambiguous: list[tuple[str, list[str]]] = field(default_factory=list)  # file, songs
    unmatched: list[str] = field(default_factory=list)
    songs_without_file: int = 0


def _label(song: Song) -> str:
    return f"{song.location} · {song.title}"


def import_lyrics(songs: list[Song], files: list[LyricsFile]) -> LyricsReport:
    """Fills the lyrics of the songs (that have none) from the files named after them."""
    report = LyricsReport()
    by_title: dict[str, list[Song]] = {}
    for song in songs:
        by_title.setdefault(compact(title_key(song.title)), []).append(song)

    candidates: dict[int, list[tuple[int, LyricsFile]]] = {}
    undecided: set[int] = set()
    for file in files:
        matched, closeness = match_file(file, by_title)
        if not matched:
            report.unmatched.append(file.path.name)
            continue
        composers = {fold(song.composer) for song in matched if song.composer}
        if len(matched) > 1 and len(composers) > 1:
            # Same title, different composers, and the name does not say which.
            report.ambiguous.append((file.path.name, [_label(song) for song in matched]))
            undecided.update(song.id for song in matched)
            continue
        # The same song filed in several places (no composer, or the same one) gets the same lyrics.
        for song in matched:
            candidates.setdefault(song.id, []).append((closeness, file))

    parsed: dict[tuple[Path, str], _Parsed] = {}
    for song in songs:
        options = candidates.get(song.id)
        if not options:
            if song.id not in undecided:
                report.songs_without_file += 1
            continue
        for _closeness, file in options:
            if (file.path, song.title) not in parsed:
                parsed[(file.path, song.title)] = read_lyrics(file, song.title)

        def rank(option: tuple[int, LyricsFile], title: str = song.title) -> tuple[Any, ...]:
            # A readable file first, then not an "[Autosaved]" copy, the closest name, the fewest
            # warnings, and the most recently changed.
            closeness, file = option
            result = parsed[(file.path, title)]
            return (result.error is not None, file.noisy, closeness, len(result.warnings), -file.path.stat().st_mtime)

        best_closeness, best = min(options, key=rank)
        result = parsed[(best.path, song.title)]
        others = [file.path.name for _, file in sorted(options, key=rank) if file is not best]
        if result.error is not None or result.lyrics is None:
            report.failed.append((_label(song), best.path.name, result.error or "no lyrics found"))
            continue
        song.lyrics = result.lyrics
        song.presentation_sequence = result.sequence
        warnings = list(result.warnings)
        if best_closeness == UNCREDITED:
            warnings.insert(0, f"the song has no composer; the file name adds {best.credit!r}")
        elif best_closeness == WITHOUT_NUMBER:
            warnings.insert(0, "matched without the number at the end of the file name")
        report.imported.append(LyricsImported(_label(song), best.path.name, warnings, others))
    return report


# --- The whole import -----------------------------------------------------------------------


@dataclass
class ImportReport:
    rows: int
    added: list[Song]
    skipped: list[Skipped]
    binders: list[tuple[str, int, int]]  # code, before, after
    removed: dict[str, int] | None = None
    removed_files: list[str] = field(default_factory=list)  # storage keys to delete after commit
    lyrics: LyricsReport | None = None

    def lines(self) -> list[str]:
        out: list[str] = []
        if self.removed is not None:
            out.append("Removed first: " + ", ".join(f"{count} {name}" for name, count in self.removed.items()) + ".")
        out.append(f"Catalogue: {self.rows} rows -> {len(self.added)} songs added.")
        out.extend(f"Category {code}: binders {before} -> {after}." for code, before, after in self.binders)
        if self.skipped:
            total = sum(len(item.titles) for item in self.skipped)
            out.append(f"Not imported ({total} songs; fix the spreadsheet and run the import again):")
            for item in self.skipped:
                rows = ", ".join(str(row.row) for row in item.rows)
                out.append(f"  {' / '.join(item.written_locations)} · {' | '.join(item.titles)}")
                out.append(f"      {item.reason} (rows {rows})")
        if self.lyrics is not None:
            lyrics = self.lyrics
            out.append(
                f"Lyrics: {len(lyrics.imported)} songs filled from PowerPoint files; "
                f"{lyrics.songs_without_file} songs have no file with their title."
            )
            checks = [item for item in lyrics.imported if item.warnings]
            if checks:
                out.append(f"  To check in the lyrics editor ({len(checks)}):")
                out.extend(f"    {item.song} <- {item.file}: {'; '.join(item.warnings)}" for item in checks)
            others = [item for item in lyrics.imported if item.alternatives]
            if others:
                out.append(f"  Songs with more than one file; the first was used ({len(others)}):")
                for item in others:
                    out.append(f"    {item.song} <- {item.file}; not used: {', '.join(item.alternatives)}")
            if lyrics.failed:
                out.append(f"  Files that could not be read ({len(lyrics.failed)}):")
                out.extend(f"    {song} <- {file}: {reason}" for song, file, reason in lyrics.failed)
            if lyrics.ambiguous:
                out.append(f"  Files named after songs by different composers, not used ({len(lyrics.ambiguous)}):")
                out.extend(f"    {file}: {' | '.join(songs)}" for file, songs in lyrics.ambiguous)
            if lyrics.unmatched:
                out.append(f"  Files whose name is not the title of a song ({len(lyrics.unmatched)}):")
                out.extend(f"    {name}" for name in lyrics.unmatched)
        return out


def clear_library(db: Session) -> tuple[dict[str, int], list[str]]:
    """Deletes every song with its files, the weekly decks and the change history (users and
    categories stay). Returns what was removed and the storage keys to delete once committed."""
    keys = [*db.scalars(select(Attachment.storage_key)), *db.scalars(select(PresentationGeneration.storage_key))]
    removed = {
        name: db.scalar(select(func.count()).select_from(model)) or 0
        for name, model in (
            ("songs", Song),
            ("song files", Attachment),
            ("weekly inputs", WeeklyPresentation),
            ("generated decks", PresentationGeneration),
            ("history entries", AuditLog),
        )
    }
    for model in (PresentationGeneration, WeeklyPresentation, Attachment, Song, AuditLog):
        db.execute(delete(model))
    return removed, [key for key in keys if key]


def import_catalog(
    db: Session, rows: list[CatalogRow], *, lyrics_folder: Path | None = None, replace: bool = False
) -> ImportReport:
    """Adds the catalogue's songs (and lyrics) in one transaction: on any error nothing changes."""
    removed, removed_files = clear_library(db) if replace else (None, [])
    if replace:
        db.flush()
    planned, skipped = _plan(db, rows)

    binders: list[tuple[str, int, int]] = []
    for category in db.scalars(select(Category).order_by(Category.sort_order)):
        needed = max((item.binder for item in planned if item.category.id == category.id), default=0)
        if needed > category.binder_count:
            binders.append((category.code, category.binder_count, needed))
            category.binder_count = needed

    now = utcnow()
    added: list[Song] = []
    for item in planned:
        values = item.values
        assert values is not None
        song = Song(
            category_id=values.category_id,
            binder_number=values.binder_number,
            page_number=values.page_number,
            title=values.title,
            composer=values.composer,
            first_sentence=values.first_sentence,
            notes=values.notes,
            created_at=now,
            updated_at=now,
        )
        song.category = item.category
        db.add(song)
        added.append(song)
    db.flush()

    report = ImportReport(len(rows), added, skipped, binders, removed, removed_files)
    if lyrics_folder is not None:
        without_lyrics = list(db.scalars(select(Song).where(Song.lyrics.is_(None)).order_by(Song.id)))
        report.lyrics = import_lyrics(without_lyrics, lyrics_files(lyrics_folder))
    db.commit()
    return report

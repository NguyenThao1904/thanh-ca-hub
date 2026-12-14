"""Reads the lyrics out of the choir's old PowerPoint files (the one-time import).

Deterministic rules only, no AI (docs/PRESENTATIONS.md, section 4). Nothing is saved here: the
result is a proposal that an admin reviews and corrects in the lyrics editor before saving.

1. Slides are read in presentation order; hidden slides are skipped.
2. The text of each slide is read shape by shape, top to bottom, left to right. Paragraphs and
   line breaks are kept as line breaks.
3. Section headings ("NHẬP LỄ: TRỜI CAO", or a much smaller line above the lyrics) are separated
   from the lyrics.
4. Slides without text (the logo between songs, picture covers) and section headings split the
   file into segments: one per song. A file with one song is one segment.
5. In a song, labels at the start of a slide ("ĐK:", "1.", "PK2:") give the verse or chorus. A
   slide without a label continues the current one; a slide with the same label continues it too,
   unless it repeats its first slide (the block is sung again).
6. Each verse number becomes one verse, every chorus occurrence the one chorus, and the order of
   the occurrences the presentation sequence.

The file is untrusted: it is opened as a ZIP with limits on the number of parts and on their
unpacked size, XML is parsed without DTDs, entities or network access, and nothing but slide
XML is read (pictures are never decoded).
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from ..text import clean_line, clean_lyrics, fold

MAX_PARTS = 5000
MAX_PART_BYTES = 20 * 1024 * 1024
MAX_XML_BYTES = 100 * 1024 * 1024
MAX_SLIDES = 500

_NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
_OLE_HEADER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# What reading a damaged, encrypted or unusual ZIP part can raise.
_UNREADABLE = (KeyError, zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError, zlib.error)
# Placeholders that never hold lyrics.
_FOOTER_PLACEHOLDERS = {"dt", "ftr", "sldNum", "hdr"}


def _tag(name: str) -> str:
    prefix, local = name.split(":")
    return f"{{{_NS[prefix]}}}{local}"


class LegacyFileError(Exception):
    """The file cannot be read; `key` is the translation key of the message."""

    def __init__(self, key: str, params: dict[str, Any] | None = None):
        super().__init__(key)
        self.key = key
        self.params = params or {}


# --- Reading the file ---------------------------------------------------------------------


class _Package:
    def __init__(self, data: bytes):
        if data.startswith(_OLE_HEADER):
            # PowerPoint 97-2003 (.ppt), or a .pptx protected with a password.
            raise LegacyFileError("errors.pptxOldFormat")
        if not data.startswith(b"PK\x03\x04"):
            raise LegacyFileError("errors.pptxType")
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
            infos = self.zip.infolist()
        except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError) as error:
            raise LegacyFileError("errors.pptxInvalid") from error
        if len(infos) > MAX_PARTS:
            raise LegacyFileError("errors.pptxInvalid")
        self.names = {info.filename for info in infos}
        if "ppt/presentation.xml" not in self.names:
            raise LegacyFileError("errors.pptxType")
        self.unpacked = 0
        self.parser = etree.XMLParser(
            resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, remove_comments=True
        )

    def xml(self, name: str) -> Any:
        try:
            info = self.zip.getinfo(name)
            if info.file_size > MAX_PART_BYTES:
                raise LegacyFileError("errors.pptxInvalid")
            with self.zip.open(info) as handle:
                data = handle.read(MAX_PART_BYTES + 1)
        except LegacyFileError:
            raise
        except _UNREADABLE as error:
            raise LegacyFileError("errors.pptxInvalid") from error
        self.unpacked += len(data)
        if len(data) > MAX_PART_BYTES or self.unpacked > MAX_XML_BYTES:
            raise LegacyFileError("errors.pptxInvalid")
        # Office files never declare a DTD; refusing them rules out entity tricks entirely.
        if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
            raise LegacyFileError("errors.pptxInvalid")
        try:
            return etree.fromstring(data, self.parser)
        except etree.XMLSyntaxError as error:
            raise LegacyFileError("errors.pptxInvalid") from error

    def relationships(self, part: str) -> dict[str, str]:
        folder, file_name = posixpath.split(part)
        rels = posixpath.join(folder, "_rels", f"{file_name}.rels")
        if rels not in self.names:
            return {}
        targets: dict[str, str] = {}
        for rel in self.xml(rels).findall("rel:Relationship", _NS):
            if rel.get("TargetMode") == "External":
                continue
            target = rel.get("Target", "")
            path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
            targets[rel.get("Id", "")] = path
        return targets


@dataclass
class _Paragraph:
    text: str
    # Size in points of the largest run with text, when the file says it.
    size: float | None


@dataclass
class _Shape:
    x: float
    y: float
    paragraphs: list[_Paragraph]


@dataclass
class _Slide:
    number: int
    shapes: list[_Shape]


@dataclass(frozen=True)
class _Transform:
    """Maps a group's inner coordinates to slide coordinates: x' = sx * x + dx."""

    sx: float = 1.0
    dx: float = 0.0
    sy: float = 1.0
    dy: float = 0.0

    def apply(self, x: float, y: float) -> tuple[float, float]:
        return self.sx * x + self.dx, self.sy * y + self.dy


def _number(element: Any, attribute: str) -> float:
    try:
        return float(element.get(attribute, 0))
    except (TypeError, ValueError):
        return 0.0


def _scale(ext: Any, child_ext: Any, attribute: str) -> float:
    if ext is None or child_ext is None or not _number(child_ext, attribute):
        return 1.0
    return _number(ext, attribute) / _number(child_ext, attribute)


def _group_transform(group: Any, outer: _Transform) -> _Transform:
    xfrm = group.find("p:grpSpPr/a:xfrm", _NS)
    if xfrm is None:
        return outer
    off, ext = xfrm.find("a:off", _NS), xfrm.find("a:ext", _NS)
    child_off, child_ext = xfrm.find("a:chOff", _NS), xfrm.find("a:chExt", _NS)
    if off is None or child_off is None:
        return outer
    sx, sy = _scale(ext, child_ext, "cx"), _scale(ext, child_ext, "cy")
    dx = _number(off, "x") - sx * _number(child_off, "x")
    dy = _number(off, "y") - sy * _number(child_off, "y")
    return _Transform(outer.sx * sx, outer.sx * dx + outer.dx, outer.sy * sy, outer.sy * dy + outer.dy)


def _paragraphs(body: Any) -> list[_Paragraph]:
    paragraphs = []
    for paragraph in body.findall("a:p", _NS):
        parts: list[str] = []
        sizes: list[float] = []
        for node in paragraph:
            if node.tag == _tag("a:r"):
                text = node.findtext("a:t", default="", namespaces=_NS)
                parts.append(text)
                properties = node.find("a:rPr", _NS)
                size = properties.get("sz", "") if properties is not None else ""
                if text.strip() and size.isdigit():
                    sizes.append(int(size) / 100)
            elif node.tag == _tag("a:br"):
                parts.append("\n")
            # Fields (slide numbers, dates) are never lyrics.
        paragraphs.append(_Paragraph("".join(parts), max(sizes) if sizes else None))
    return paragraphs


def _shape(shape: Any, transform: _Transform) -> _Shape | None:
    body = shape.find("p:txBody", _NS)
    if body is None:
        return None
    placeholder = shape.find("p:nvSpPr/p:nvPr/p:ph", _NS)
    if placeholder is not None and placeholder.get("type") in _FOOTER_PLACEHOLDERS:
        return None
    paragraphs = _paragraphs(body)
    if not any(paragraph.text.strip() for paragraph in paragraphs):
        return None
    offset = shape.find("p:spPr/a:xfrm/a:off", _NS)
    if offset is not None:
        x, y = transform.apply(_number(offset, "x"), _number(offset, "y"))
    elif placeholder is not None and placeholder.get("type") in ("title", "ctrTitle"):
        x, y = 0.0, -1.0  # positioned by the layout: a title comes first
    else:
        x, y = 0.0, 1e12
    return _Shape(x, y, paragraphs)


def _collect(container: Any, transform: _Transform, shapes: list[_Shape]) -> None:
    for child in container:
        if child.tag == _tag("p:sp"):
            found = _shape(child, transform)
            if found is not None:
                shapes.append(found)
        elif child.tag == _tag("p:grpSp"):
            _collect(child, _group_transform(child, transform), shapes)
        elif child.tag == _tag("mc:AlternateContent"):
            # The fallback is what older PowerPoint versions show; reading both would repeat text.
            branch = child.find("mc:Fallback", _NS)
            if branch is None:
                branch = child.find("mc:Choice", _NS)
            if branch is not None:
                _collect(branch, transform, shapes)


def _read_slides(package: _Package) -> tuple[int, list[_Slide], int]:
    """Slide count, the visible slides with their text shapes, and the number of hidden slides."""
    presentation = package.xml("ppt/presentation.xml")
    targets = package.relationships("ppt/presentation.xml")
    slide_ids = presentation.findall("p:sldIdLst/p:sldId", _NS)
    if len(slide_ids) > MAX_SLIDES:
        raise LegacyFileError("errors.pptxTooManySlides", {"max": MAX_SLIDES})
    slides: list[_Slide] = []
    hidden = 0
    for number, slide_id in enumerate(slide_ids, start=1):
        target = targets.get(slide_id.get(_tag("r:id"), ""))
        if not target or target not in package.names:
            continue
        root = package.xml(target)
        if root.get("show") in ("0", "false"):
            hidden += 1
            continue
        shapes: list[_Shape] = []
        tree = root.find("p:cSld/p:spTree", _NS)
        if tree is not None:
            _collect(tree, _Transform(), shapes)
        shapes.sort(key=lambda shape: (shape.y, shape.x))
        slides.append(_Slide(number, shapes))
    return len(slide_ids), slides, hidden


# --- Headings and labels ------------------------------------------------------------------

_SECTION_NAME = r"^(?:ca\s+|bai\s+ca\s+)?(nhap le|dap ca|thanh vinh dap ca|dang le|hiep le|ket le|tung ho tin mung)"
# "NHẬP LỄ: TRỜI CAO": the section name followed by a colon or dash (or nothing). Without them,
# "Dâng lễ vật lên Chúa" is the first line of a song, not a heading.
_SECTION_HEADING = re.compile(_SECTION_NAME + r"\s*(?:[:\-–—]|$)")
# Any line starting with a section name, for lines already known to be headings (smaller text).
_SECTION_START = re.compile(_SECTION_NAME + r"\b")
_SECTIONS = {
    "nhap le": "nhap_le",
    "dap ca": "dap_ca",
    "thanh vinh dap ca": "dap_ca",
    "dang le": "dang_le",
    "hiep le": "hiep_le",
    "ket le": "ket_le",
    "tung ho tin mung": "alleluia",
}
# A line this much smaller than the lyrics, at the top of the slide, is a heading.
_HEADING_RATIO = 0.6
_MAX_HEADING_CHARS = 100

_LABEL = re.compile(
    r"^(?:"
    r"(?P<chorus>đ\.?\s?k\.?|d\.?k\.?|điệp\s+khúc)\s*(?P<chorus_number>\d)?(?![^\W\d_])"
    r"|(?:p\.?\s?k\.?|phiên\s+khúc|tk)\s*(?P<verse>\d{1,2})(?!\d)"
    r"|(?P<coda>kết|coda)(?=\s*:)"
    r"|(?P<number>\d{1,2})(?=\s*[.:)/])"
    r")\s*[.:)/\-–—]?\s*",
    re.IGNORECASE,
)
CHORUS_LABEL = "ĐK"


@dataclass(frozen=True)
class Label:
    chorus: bool
    # The block's label: "ĐK" for the chorus, "1", "2", ... for verses, "Kết", or "ĐK2" for a
    # second chorus (kept as a verse: a song has one chorus).
    key: str
    rest: str


def split_label(text: str) -> Label | None:
    """The label at the start of a slide's text, and the text after it."""
    match = _LABEL.match(text)
    if match is None:
        return None
    rest = text[match.end() :].strip()
    if match.group("chorus"):
        number = match.group("chorus_number")
        if number and number != "1":
            return Label(False, f"{CHORUS_LABEL}{number}", rest)
        return Label(True, CHORUS_LABEL, rest)
    if match.group("verse"):
        return Label(False, str(int(match.group("verse"))), rest)
    if match.group("coda"):
        return Label(False, "Kết", rest)
    return Label(False, str(int(match.group("number"))), rest)


def _heading_section(text: str, *, strict: bool = True) -> tuple[str, str] | None:
    """("nhap_le", "TRỜI CAO") for "NHẬP LỄ: TRỜI CAO"."""
    line = clean_line(text)
    if len(line) > _MAX_HEADING_CHARS:
        return None
    match = (_SECTION_HEADING if strict else _SECTION_START).match(fold(line))
    if match is None:
        return None
    separator = re.search(r"[:\-–—]", line)
    if separator is not None:
        title = line[separator.end() :]
    else:
        title = " ".join(line.split(" ")[len(match.group(1).split(" ")) :])
    return _SECTIONS[match.group(1)], clean_line(title)


@dataclass
class _SlideText:
    number: int
    headings: list[str]
    text: str


def _split_heading(slide: _Slide) -> _SlideText:
    paragraphs = [paragraph for shape in slide.shapes for paragraph in shape.paragraphs if paragraph.text.strip()]
    sizes = [paragraph.size for paragraph in paragraphs if paragraph.size]
    body_size = max(sizes) if sizes else None
    headings: list[str] = []
    index = 0
    # At most two heading lines, and never the last line (a slide is not only a heading).
    while index < len(paragraphs) - 1 and len(headings) < 2:
        paragraph = paragraphs[index]
        line = clean_line(paragraph.text)
        small = (
            body_size is not None
            and paragraph.size is not None
            and paragraph.size <= body_size * _HEADING_RATIO
            and "\n" not in paragraph.text.strip()
            and len(line) <= _MAX_HEADING_CHARS
        )
        if split_label(line) is not None or not (_heading_section(line) or small):
            break
        headings.append(line)
        index += 1
    text = clean_lyrics("\n".join(paragraph.text for paragraph in paragraphs[index:]))
    return _SlideText(slide.number, headings, text)


# --- Segments and structure ---------------------------------------------------------------


@dataclass
class SourceSlide:
    number: int
    text: str
    label: str | None = None
    role: str = "lyrics"  # "lyrics" or "title"
    block_id: str | None = None


@dataclass
class Segment:
    kind: str  # "song", "dap_ca" or "alleluia"
    section: str | None
    title: str | None
    slides: list[SourceSlide] = field(default_factory=list)
    lyrics: dict[str, Any] | None = None
    sequence: list[str] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)

    @property
    def first_slide(self) -> int:
        return self.slides[0].number

    @property
    def last_slide(self) -> int:
        return self.slides[-1].number


@dataclass
class LegacyDeck:
    slide_count: int
    segments: list[Segment]
    suggested: int
    warnings: list[dict[str, Any]]


def _starts_with_alleluia(text: str) -> bool:
    return fold(text).startswith("alleluia")


def _segments(slides: list[_SlideText]) -> tuple[list[Segment], int]:
    segments: list[Segment] = []
    current: Segment | None = None
    previous_kind: str | None = None
    without_text = 0
    for slide in slides:
        if not slide.text and not slide.headings:
            # The logo between songs, a picture cover, an empty slide: the end of a song.
            without_text += 1
            if current is not None:
                previous_kind = current.kind
            current = None
            continue
        section = next((found for line in slide.headings if (found := _heading_section(line, strict=False))), None)
        title = section[1] if section else (slide.headings[0] if slide.headings else None)
        same_song = False
        if current is not None and section is None:
            # No section name: the same song, unless a different heading starts.
            same_song = title is None or fold(title) == fold(current.title or title)
        elif current is not None and section is not None:
            # Some files repeat "NHẬP LỄ: TRỜI CAO" on every slide of the song.
            same_song = current.section == section[0] and fold(current.title or "") == fold(title or "")
        if current is not None and current.kind == "dap_ca" and section is None and _starts_with_alleluia(slide.text):
            same_song = False
        if not same_song:
            if current is not None:
                previous_kind = current.kind
            kind = "song"
            if section is not None and section[0] in ("dap_ca", "alleluia"):
                kind = section[0]
            elif section is None and previous_kind == "dap_ca" and _starts_with_alleluia(slide.text):
                kind = "alleluia"
            current = Segment(kind, section[0] if section and kind == "song" else None, title)
            segments.append(current)
        assert current is not None
        if slide.text:
            current.slides.append(SourceSlide(slide.number, slide.text))
    return [segment for segment in segments if segment.slides], without_text


def _looks_like_title(text: str) -> bool:
    return "\n" not in text and len(text) <= 80 and len(text.split(" ")) <= 12


def _title_key(text: str | None) -> str:
    """A title for comparison: "ĐỂ CHÚA ĐẾN", "Để Chúa Đến!" and "De-Chua-Den" are the same."""
    return re.sub(r"[^0-9a-z]+", " ", fold(text)).strip()


def file_title(file_name: str | None) -> str:
    """The title an old file is named after: "De-Chua-Den.pptx" -> "De Chua Den"."""
    stem = (file_name or "").rsplit(".", 1)[0]
    return re.sub(r"[-_.]+", " ", stem).strip()


def _title_slide(slides: list[SourceSlide], known: set[str]) -> str | None:
    """The song's title if the first slide shows it (perhaps with the composer below) instead of
    lyrics. `known` holds the title keys of the song being imported and of the file name."""
    if len(slides) < 2 or split_label(slides[0].text) is not None:
        return None
    first, *rest = slides[0].text.split("\n")
    if not _looks_like_title(first):
        return None
    if not rest:
        # One line: the song's title, or an upper-case line just before the first label.
        if _title_key(first) in known or (first.isupper() and split_label(slides[1].text) is not None):
            return first
        return None
    # Title and credits ("Lm. Thành Tâm"): two lines may as well be lyrics, so only when the first
    # line is the known title.
    credits = [line for line in rest if line]
    if len(credits) <= 2 and all(len(line) <= 60 for line in credits) and _title_key(first) in known:
        return first
    return None


@dataclass
class _Occurrence:
    chorus: bool
    key: str
    texts: list[str] = field(default_factory=list)
    slides: list[SourceSlide] = field(default_factory=list)


def _structure(segment: Segment, known_titles: set[str]) -> None:
    """Fills the segment's lyrics, sequence and warnings from its slides."""
    slides = segment.slides
    title = _title_slide(slides, (known_titles | {_title_key(segment.title)}) - {""})
    if title is not None:
        slides[0].role = "title"
        segment.title = segment.title or title
        segment.warnings.append({"key": "warnings.titleSlideSkipped", "params": {"slide": slides[0].number}})

    occurrences: list[_Occurrence] = []
    current: _Occurrence | None = None
    for slide in slides:
        if slide.role != "lyrics":
            continue
        label = split_label(slide.text)
        if label is None:
            if current is None:
                current = _Occurrence(False, "")
                occurrences.append(current)
            current.texts.append(slide.text)
            current.slides.append(slide)
            continue
        slide.label = label.key
        repeated = current is not None and current.texts and label.rest == current.texts[0]
        if current is None or current.key != label.key or repeated or (not label.rest and current.texts):
            current = _Occurrence(label.chorus, label.key)
            occurrences.append(current)
        if label.rest:
            current.texts.append(label.rest)
        current.slides.append(slide)

    def best(group: list[_Occurrence]) -> _Occurrence:
        return max(group, key=lambda occurrence: len(occurrence.texts))

    chorus_group = [occurrence for occurrence in occurrences if occurrence.chorus and occurrence.texts]
    chorus = None
    if chorus_group:
        chosen = best(chorus_group)
        chorus = {"id": "chorus", "label": CHORUS_LABEL, "slides": chosen.texts}
        differing = [occurrence for occurrence in chorus_group if occurrence.texts != chosen.texts]
        if differing:
            numbers = ", ".join(str(slide.number) for occurrence in differing for slide in occurrence.slides[:1])
            segment.warnings.append({"key": "warnings.chorusDiffers", "params": {"slides": numbers}})

    verses: list[dict[str, Any]] = []
    verse_ids: dict[str, str] = {}
    for occurrence in occurrences:
        if occurrence.chorus or not occurrence.texts or occurrence.key in verse_ids:
            continue
        group = [other for other in occurrences if not other.chorus and other.key == occurrence.key and other.texts]
        chosen = best(group)
        verse_ids[occurrence.key] = f"verse_{len(verses) + 1}"
        verses.append({"id": verse_ids[occurrence.key], "label": occurrence.key, "slides": chosen.texts})
        if any(other.texts != chosen.texts for other in group):
            segment.warnings.append({"key": "warnings.verseDiffers", "params": {"label": occurrence.key or "—"}})
        if occurrence.key.startswith(CHORUS_LABEL):
            segment.warnings.append({"key": "warnings.extraChorus", "params": {"label": occurrence.key}})

    sequence: list[str] = []
    for occurrence in occurrences:
        block_id = "chorus" if occurrence.chorus else verse_ids.get(occurrence.key)
        if block_id is None or (occurrence.chorus and chorus is None):
            continue
        sequence.append(block_id)
        for slide in occurrence.slides:
            slide.block_id = block_id

    labelled = [occurrence for occurrence in occurrences if occurrence.key]
    if occurrences and not labelled:
        segment.warnings.append({"key": "warnings.noLabels", "params": {}})
    elif occurrences and not occurrences[0].key:
        segment.warnings.append({"key": "warnings.unlabeledStart", "params": {}})
    segment.lyrics = {"verses": verses, "chorus": chorus} if verses or chorus else None
    segment.sequence = sequence


def _suggest(segments: list[Segment], title_hint: str | None) -> int:
    if title_hint:
        wanted = fold(title_hint)
        for index, segment in enumerate(segments):
            if fold(segment.title or "") == wanted:
                return index
    for index, segment in enumerate(segments):
        if segment.section is not None:
            return index
    return max(range(len(segments)), key=lambda index: len(segments[index].slides))


def read_legacy_deck(data: bytes, title_hint: str | None = None, file_name: str | None = None) -> LegacyDeck:
    """The songs found in an old .pptx, as proposals. `title_hint` is the title of the song being
    imported: it recognises a title slide and preselects the right song in a weekly deck. The file
    name ("De-Chua-Den.pptx") helps recognise a title slide too."""
    package = _Package(data)
    slide_count, slides, hidden = _read_slides(package)
    segments, without_text = _segments([_split_heading(slide) for slide in slides])
    songs = [segment for segment in segments if segment.kind == "song"]
    known_titles = {_title_key(title_hint), _title_key(file_title(file_name))} - {""}
    for segment in songs:
        _structure(segment, known_titles)
    songs = [segment for segment in songs if segment.lyrics is not None]
    if any(segment.section for segment in songs):
        # A weekly deck: text without a section heading and without labels is its cover page.
        songs = [segment for segment in songs if segment.section or any(slide.label for slide in segment.slides)]
    if not songs:
        raise LegacyFileError("errors.pptxNoLyrics")

    warnings: list[dict[str, Any]] = []
    if len(songs) > 1:
        warnings.append({"key": "warnings.severalSongs", "params": {"count": len(songs)}})
    if hidden:
        warnings.append({"key": "warnings.hiddenSlidesSkipped", "params": {"count": hidden}})
    if without_text:
        warnings.append({"key": "warnings.emptySlidesSkipped", "params": {"count": without_text}})
    return LegacyDeck(slide_count, songs, _suggest(songs, title_hint), warnings)

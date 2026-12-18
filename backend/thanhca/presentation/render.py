"""The rendering engine shared by both templates: weekly content + template -> an editable .pptx.

Every slide is built from text boxes with explicit fonts, sizes and colours, so the file looks
the same in any PowerPoint and all text stays editable. Font sizes are chosen by fit.py; text
that does not fit at the minimum size is split into more slides, and the split is reported
as a warning.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.presentation import Presentation as PresentationObject
from pptx.slide import Slide
from pptx.util import Emu

from .content import SongContent, WeeklyContent, framed_alleluia, label_prefix
from .fit import Area, FittedText, best_size, fit_text, layout, sizes, wrap
from .fit import TextStyle as FitStyle
from .liturgy import LiturgicalWeek
from .templates.base import (
    COVER,
    SECTION_HEADINGS,
    SEPARATOR,
    SONG_SECTIONS,
    Box,
    PresentationTemplate,
    TextStyle,
)

EMU_PER_INCH = 914400
AUTHOR = "Thánh Ca Hub"
ASSETS_DIR = Path(__file__).with_name("assets")
_ALIGN = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}
_ANCHOR = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE, "bottom": MSO_ANCHOR.BOTTOM}
_ALLELUIA = re.compile(r"\ballel[uú]ia\b[!.]*", re.IGNORECASE)


@dataclass(frozen=True)
class Run:
    text: str
    color: str


@dataclass
class RenderResult:
    data: bytes
    slide_count: int
    # Translation keys with parameters, e.g. {"key": "warnings.slideSplit", "params": {...}}.
    warnings: list[dict[str, Any]] = field(default_factory=list)


def _emu(inches: float) -> Emu:
    return Emu(round(inches * EMU_PER_INCH))


def bundled_asset(name: str) -> Path:
    return ASSETS_DIR / name


# --- The base deck ------------------------------------------------------------------------


def _new_presentation(template: PresentationTemplate) -> tuple[PresentationObject, Any]:
    """An empty 16:9 deck whose master is dark blue with light text, with one blank layout."""
    prs = Presentation()
    old_width = prs.slide_width
    prs.slide_width = _emu(template.slide_width)
    prs.slide_height = _emu(template.slide_height)
    master = prs.slide_master

    # Slides added later by hand in PowerPoint get the same background and light text.
    fill = master.background.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor.from_string(template.background)
    clr_map = master._element.find(qn("p:clrMap"))
    clr_map.set("bg1", "dk1")
    clr_map.set("tx1", "lt1")
    clr_map.set("bg2", "dk2")
    clr_map.set("tx2", "lt2")

    blank = next(layout for layout in prs.slide_layouts if layout.name == "Blank")
    for slide_layout in list(prs.slide_layouts):
        if slide_layout.part is not blank.part:
            prs.slide_layouts.remove(slide_layout)

    # The built-in master was drawn for 4:3 slides: stretch its placeholders to the new width.
    scale = prs.slide_width / old_width
    for shape in [*master.placeholders, *blank.placeholders]:
        if shape._element.xfrm is not None:
            shape.left = Emu(round(shape.left * scale))
            shape.width = Emu(round(shape.width * scale))
    return prs, blank


_APP_PROPERTIES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
    'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
    "<TotalTime>0</TotalTime><Application>{application}</Application>"
    "<PresentationFormat>Widescreen</PresentationFormat><Slides>{slides}</Slides><Notes>{notes}</Notes>"
    "<HiddenSlides>0</HiddenSlides><ScaleCrop>false</ScaleCrop><LinksUpToDate>false</LinksUpToDate>"
    "<SharedDoc>false</SharedDoc><HyperlinksChanged>false</HyperlinksChanged></Properties>"
)


def _clean_package(prs: PresentationObject) -> None:
    """Drop what python-pptx's built-in starting file carries but this deck is not: its preview
    picture, printer settings and "4:3 on-screen show" properties."""
    package = prs.part.package
    # Both relationships exist only at the package level (the file's _rels/.rels).
    for rel in list(package.iter_rels()):
        if rel.reltype == RT.THUMBNAIL:
            package.drop_rel(rel.rId)
        elif rel.reltype == RT.EXTENDED_PROPERTIES:
            notes = sum(1 for slide in prs.slides if slide.has_notes_slide)
            rel.target_part.blob = _APP_PROPERTIES.format(
                application=escape(AUTHOR), slides=len(prs.slides), notes=notes
            ).encode("utf-8")
    for rel_id, rel in list(prs.part.rels.items()):
        if rel.reltype == RT.PRINTER_SETTINGS:
            prs.part.drop_rel(rel_id)


def _set_properties(prs: PresentationObject, template: PresentationTemplate, title: str) -> None:
    properties = prs.core_properties
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    properties.title = title
    properties.author = AUTHOR
    properties.last_modified_by = AUTHOR
    properties.subject = ""
    properties.keywords = template.version
    properties.comments = f"{AUTHOR} · {template.version}"
    properties.category = ""
    properties.revision = 1
    properties.created = now
    properties.modified = now


def _picture_background(slide: Slide, image: bytes) -> None:
    """The picture as the slide's own background (PowerPoint's Format Background > Picture fill),
    stretched over the slide: it was cropped to the slide's proportions when it was uploaded."""
    _part, rel_id = slide.part.get_or_add_image_part(io.BytesIO(image))
    c_sld = slide._element.cSld
    for old in c_sld.findall(qn("p:bg")):
        c_sld.remove(old)
    background = parse_xml(
        f'<p:bg {nsdecls("p", "a", "r")}><p:bgPr><a:blipFill dpi="0" rotWithShape="1">'
        f'<a:blip r:embed="{rel_id}"/><a:srcRect/><a:stretch><a:fillRect/></a:stretch></a:blipFill>'
        "<a:effectLst/></p:bgPr></p:bg>"
    )
    c_sld.insert(0, background)


# --- Text boxes ---------------------------------------------------------------------------


def _style_run(rpr: Any, style: TextStyle, size: float, color: str | None) -> None:
    rpr.set("lang", "vi-VN")
    rpr.set("altLang", "en-US")
    rpr.set("sz", str(round(size * 100)))
    rpr.set("b", "1" if style.bold else "0")
    rpr.set("i", "1" if style.italic else "0")
    if style.char_spacing:
        rpr.set("spc", str(round(style.char_spacing * 100)))
    rpr.set("dirty", "0")
    for child in list(rpr):
        rpr.remove(child)
    if color:
        solid = etree.SubElement(rpr, qn("a:solidFill"))
        etree.SubElement(solid, qn("a:srgbClr"), val=color)
    etree.SubElement(rpr, qn("a:latin"), typeface=style.font)
    etree.SubElement(rpr, qn("a:cs"), typeface=style.font)


def add_text_box(
    slide: Slide,
    box: Box,
    name: str,
    paragraphs: list[list[Run]],
    style: TextStyle,
    size: float,
    insets: Any,
) -> None:
    shape = slide.shapes.add_textbox(_emu(box.x), _emu(box.y), _emu(box.w), _emu(box.h))
    shape.name = name
    frame = shape.text_frame
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.margin_left = frame.margin_right = _emu(insets.x)
    frame.margin_top = frame.margin_bottom = _emu(insets.y)
    frame.vertical_anchor = _ANCHOR[box.anchor]
    for index, runs in enumerate(paragraphs):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = _ALIGN[style.align]
        for run in runs:
            if not run.text:
                continue
            text_run = paragraph.add_run()
            text_run.text = run.text
            _style_run(text_run._r.get_or_add_rPr(), style, size, run.color)
        # Empty lines keep the line height of the text around them.
        _style_run(paragraph._p.get_or_add_endParaRPr(), style, size, style.color)


def _lines(text: str, color: str) -> list[list[Run]]:
    """One paragraph per line: line breaks matter for singing, and PowerPoint does not stretch
    the last line of a justified paragraph (it would stretch a line ending in a soft break)."""
    return [[Run(line, color)] for line in text.split("\n")]


def _highlighted_lines(text: str, color: str, highlight: str) -> list[list[Run]]:
    paragraphs: list[list[Run]] = []
    for line in text.split("\n"):
        runs: list[Run] = []
        position = 0
        for match in _ALLELUIA.finditer(line):
            if match.start() > position:
                runs.append(Run(line[position : match.start()], color))
            runs.append(Run(match.group(0), highlight))
            position = match.end()
        if position < len(line):
            runs.append(Run(line[position:], color))
        paragraphs.append(runs or [Run("", color)])
    return paragraphs


# --- Layout -------------------------------------------------------------------------------
# Plain functions, used both to build the slides and to tell the lyrics editor in advance how
# a slide will come out (measure.py), so the two can never disagree.


def fit_style(style: TextStyle) -> FitStyle:
    return FitStyle(italic=style.italic, char_spacing=style.char_spacing)


def cover_lines(template: PresentationTemplate, week: LiturgicalWeek) -> list[str]:
    """The first slide's lines, filled from the week ("THỨ NĂM TUẦN I", "MÙA VỌNG", "NĂM B")."""
    values = week.cover_values()
    return [line.format_map(values) for line in template.cover.lines]


def cover_size(template: PresentationTemplate, lines: list[str]) -> float:
    """The largest size at which each line of the first slide stays on one line."""
    style = template.cover.style
    width = template.full_slide_box().area(template.insets).width
    for size in sizes(style.size, style.minimum):
        if all(len(wrap(line, size, fit_style(style), width)) <= 1 for line in lines):
            return size
    return style.minimum


def song_heading(section: str, title: str) -> str:
    return f"{SECTION_HEADINGS[section]}: {title.upper()}"


def lyric_style(template: PresentationTemplate, chorus: bool) -> TextStyle:
    style = template.lyrics
    return replace(style, italic=True) if chorus and template.chorus_italic else style


def lyric_text(template: PresentationTemplate, text: str, label: str, first_of_block: bool) -> str:
    """The text of a lyric slide as projected: with "1. " or "ĐK: " in front where the label is shown."""
    show_label = first_of_block or template.label_on_every_slide
    return (label_prefix(label) if show_label else "") + text


def heading_layout(template: PresentationTemplate, text: str) -> tuple[Box, float]:
    """The box and font size of a section heading: one line at the largest size that allows it,
    otherwise wrapped at the minimum size."""
    style = template.heading
    fit = fit_style(style)
    width = template.body_box().area(template.insets).width
    single_line = Area(width, style.size * 1.3)
    size = best_size(text, fit, single_line, style.size, style.minimum) or style.minimum
    lines = len(layout(text, size, fit, width))
    return template.heading_box(lines, size), size


@dataclass(frozen=True)
class TextLayout:
    """Where a text goes: the heading (box and size) on the first slide, if any, and the text
    split into one or more slides."""

    heading: tuple[Box, float] | None
    first_box: Box
    next_box: Box
    parts: list[FittedText]


def layout_text(template: PresentationTemplate, heading: str | None, text: str, style: TextStyle) -> TextLayout:
    heading_box = heading_layout(template, heading) if heading else None
    first_box = template.body_box_below(heading_box[0]) if heading_box else template.body_box()
    next_box = template.body_box()
    parts = fit_text(
        text,
        fit_style(style),
        first_box.area(template.insets),
        style.size,
        style.minimum,
        next_area=next_box.area(template.insets),
    )
    return TextLayout(heading_box, first_box, next_box, parts)


# --- Slides -------------------------------------------------------------------------------


class _Builder:
    def __init__(self, template: PresentationTemplate, asset: Callable[[str], Path], cover_image: bytes | None):
        self.template = template
        self.asset = asset
        self.cover_image = cover_image
        self.prs, self.layout = _new_presentation(template)
        self.warnings: list[dict[str, Any]] = []

    def new_slide(self, background: str | None = None) -> Slide:
        slide = self.prs.slides.add_slide(self.layout)
        if background and background != self.template.background:
            fill = slide.background.fill
            fill.solid()
            fill.fore_color.rgb = RGBColor.from_string(background)
        return slide

    # Fixed slides

    def cover(self, week: LiturgicalWeek) -> None:
        template = self.template
        cover = template.cover
        slide = self.new_slide()
        if self.cover_image is not None:
            _picture_background(slide, self.cover_image)
        lines = cover_lines(template, week)
        if lines:
            add_text_box(
                slide,
                template.full_slide_box(),
                "Trang bìa",
                [[Run(line, cover.style.color)] for line in lines],
                cover.style,
                cover_size(template, lines),
                template.insets,
            )
        if cover.note and lines and not week.complete:
            slide.notes_slide.notes_text_frame.text = cover.note

    def separator(self) -> None:
        separator = self.template.separator
        slide = self.new_slide(separator.background)
        path = self.asset(separator.image)
        picture = slide.shapes.add_picture(str(path), 0, 0)
        # Keep the picture's proportions and centre it on the slide.
        width, height = self.prs.slide_width, self.prs.slide_height
        ratio = min(width / picture.width, height / picture.height)
        picture.width = Emu(round(picture.width * ratio))
        picture.height = Emu(round(picture.height * ratio))
        picture.left = Emu((width - picture.width) // 2)
        picture.top = Emu((height - picture.height) // 2)
        picture.name = "Logo"

    # Section slides

    def text_slides(
        self,
        heading: str | None,
        text: str,
        style: TextStyle,
        paragraphs: Callable[[str], list[list[Run]]],
        name: str,
    ) -> list[FittedText]:
        """Slides for a text: the heading (if any) and the text on the first one, the rest after it."""
        template = self.template
        planned = layout_text(template, heading, text, style)
        first = self.new_slide()
        if heading and planned.heading:
            box, size = planned.heading
            heading_style = template.heading
            add_text_box(
                first, box, "Tiêu đề", _lines(heading, heading_style.color), heading_style, size, template.insets
            )
        for index, chunk in enumerate(planned.parts):
            slide = first if index == 0 else self.new_slide()
            box = planned.first_box if index == 0 else planned.next_box
            add_text_box(slide, box, name, paragraphs(chunk.text), style, chunk.size, template.insets)
        return planned.parts

    def song(self, song: SongContent) -> None:
        template = self.template
        heading = song_heading(song.section, song.title)
        for position, lyric in enumerate(song.slides):
            style = lyric_style(template, lyric.chorus)
            text = lyric_text(template, lyric.text, lyric.label, lyric.first_of_block)
            fitted = self.text_slides(
                heading if position == 0 else None,
                text,
                style,
                lambda chunk, color=style.color: _lines(chunk, color),
                "Lời bài hát",
            )
            if len(fitted) > 1:
                self.warnings.append(
                    {
                        "key": "warnings.slideSplit",
                        "params": {
                            "section": SECTION_HEADINGS[song.section],
                            "title": song.title,
                            "block": label_prefix(lyric.label).strip(" .:") or lyric.block_id,
                            "slide": lyric.number_in_block,
                            "count": len(fitted),
                        },
                    }
                )

    def psalm(self, content: WeeklyContent) -> None:
        style = self.template.psalm
        reference = content.psalm_reference.strip()
        heading = f"{SECTION_HEADINGS['dap_ca']}: {reference.upper()}" if reference else SECTION_HEADINGS["dap_ca"]
        fitted = self.text_slides(
            heading, content.psalm_text, style, lambda chunk: _lines(chunk, style.color), "Đáp ca"
        )
        if len(fitted) > 1:
            self.warnings.append(
                {"key": "warnings.textSplit", "params": {"section": SECTION_HEADINGS["dap_ca"], "count": len(fitted)}}
            )

    def alleluia(self, content: WeeklyContent) -> None:
        template = self.template
        style = template.alleluia
        fitted = self.text_slides(
            None,
            framed_alleluia(content.alleluia_text, template.alleluia_opening, template.alleluia_closing),
            style,
            lambda chunk: _highlighted_lines(chunk, style.color, template.alleluia_highlight),
            "Alleluia",
        )
        if len(fitted) > 1:
            self.warnings.append({"key": "warnings.textSplit", "params": {"section": "ALLELUIA", "count": len(fitted)}})

    def build(self, content: WeeklyContent, title: str) -> RenderResult:
        for item in self.template.structure:
            if item == COVER:
                self.cover(content.week)
            elif item == SEPARATOR:
                self.separator()
            elif item in SONG_SECTIONS:
                for position, song in enumerate(content.songs[item]):
                    if position > 0 and self.template.separator_between_songs:
                        self.separator()
                    self.song(song)
            elif item == "dap_ca":
                self.psalm(content)
            elif item == "alleluia":
                self.alleluia(content)
            else:  # pragma: no cover - templates are checked by the tests
                raise ValueError(f"Unknown template item {item!r}")
        _set_properties(self.prs, self.template, title)
        _clean_package(self.prs)
        buffer = io.BytesIO()
        self.prs.save(buffer)
        return RenderResult(buffer.getvalue(), len(self.prs.slides), self.warnings)


def render_presentation(
    content: WeeklyContent,
    template: PresentationTemplate,
    asset: Callable[[str], Path] = bundled_asset,
    *,
    cover_image: bytes | None = None,
    title: str | None = None,
) -> RenderResult:
    """The deck for one template. `asset` finds fixed pictures (the separator logo) by file name;
    `cover_image` (JPEG, 16:9) is the first slide's background; `title` is stored in the file's
    properties (the template's title by default)."""
    return _Builder(template, asset, cover_image).build(content, title or template.title)

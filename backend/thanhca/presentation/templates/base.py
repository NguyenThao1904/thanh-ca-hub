"""What a weekly PowerPoint template is made of. The values of each template are in thu_nam.py and cn.py.

All sizes are in inches (slide geometry) or points (fonts), colours are hex RGB without "#".
The rendering engine (thanhca/presentation/render.py) is shared by every template.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from ..fit import LINE_HEIGHT, Area

# Sections of the Mass, in the order the generated deck shows them.
SONG_SECTIONS = ("nhap_le", "dang_le", "hiep_le", "ket_le")
TEXT_SECTIONS = ("dap_ca", "alleluia")
SECTIONS = ("nhap_le", "dap_ca", "alleluia", "dang_le", "hiep_le", "ket_le")
# Headings shown on the first slide of a section ("NHẬP LỄ: ĐỂ CHÚA ĐẾN"). Alleluia has none.
SECTION_HEADINGS = {
    "nhap_le": "NHẬP LỄ",
    "dap_ca": "ĐÁP CA",
    "dang_le": "DÂNG LỄ",
    "hiep_le": "HIỆP LỄ",
    "ket_le": "KẾT LỄ",
}

# Items of a template's structure: sections, plus fixed slides.
COVER = "cover"
SEPARATOR = "separator"
StructureItem = Literal["cover", "separator", "nhap_le", "dap_ca", "alleluia", "dang_le", "hiep_le", "ket_le"]

Align = Literal["left", "center", "right", "justify"]
Anchor = Literal["top", "middle", "bottom"]

POINTS_PER_INCH = 72


@dataclass(frozen=True)
class TextStyle:
    """Font settings of one kind of text. The font is measured as Arial Bold (see fit.py)."""

    size: float
    color: str
    min_size: float | None = None
    bold: bool = True
    italic: bool = False
    align: Align = "justify"
    # Extra space after each character in points (negative: tighter, as in the choir's decks).
    char_spacing: float = 0.0
    font: str = "Arial"

    @property
    def minimum(self) -> float:
        return self.min_size if self.min_size is not None else self.size


@dataclass(frozen=True)
class Margins:
    """Distance between the slide edges and the text boxes."""

    left: float = 0.2
    right: float = 0.2
    top: float = 0.08
    bottom: float = 0.08


@dataclass(frozen=True)
class Insets:
    """Inner margins of every text box (PowerPoint's defaults)."""

    x: float = 0.1
    y: float = 0.05


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float
    anchor: Anchor = "top"

    def area(self, insets: Insets) -> Area:
        return Area(
            width=(self.w - 2 * insets.x) * POINTS_PER_INCH,
            height=(self.h - 2 * insets.y) * POINTS_PER_INCH,
        )


@dataclass(frozen=True)
class Cover:
    """The first slide: lines of text (none for an empty slide), over the picture uploaded for it,
    if any. "{week}", "{season}" and "{year}" in a line are filled from the week chosen in the
    form ("I", "MÙA VỌNG", "B"; "…" for a part not given, to be typed in PowerPoint)."""

    lines: tuple[str, ...]
    style: TextStyle
    # Speaker note on the cover slide (not projected) while a part of the title is missing,
    # reminding to type it ("" for none).
    note: str


@dataclass(frozen=True)
class Separator:
    """A full-slide picture between sections (the parish logo)."""

    image: str  # file name in thanhca/presentation/assets (or DATA_DIR/presentation to replace it)
    background: str


@dataclass(frozen=True)
class PresentationTemplate:
    id: Literal["THU_NAM", "CN"]
    version: str
    # The start of the usual file name, followed by the week ("Thứ Năm 1B MV"; liturgy.deck_name).
    day_name: str
    # The document title stored in the file when none is given.
    title: str
    structure: tuple[StructureItem, ...]
    background: str
    heading: TextStyle
    lyrics: TextStyle
    psalm: TextStyle
    alleluia: TextStyle
    # Colour of the word "Alleluia" on the Alleluia slide (the rest uses alleluia.color).
    alleluia_highlight: str
    cover: Cover
    separator: Separator
    # PowerPoint's "Widescreen" 16:9 size (12192000 x 6858000 EMU).
    slide_width: float = 40 / 3
    slide_height: float = 7.5
    margins: Margins = field(default_factory=Margins)
    insets: Insets = field(default_factory=Insets)
    # Choruses (ĐK) are italic in the choir's decks; verses are not.
    chorus_italic: bool = True
    # Repeat the label ("1.", "ĐK:") on every slide of a verse or chorus, not only the first.
    label_on_every_slide: bool = True
    # Vertical position of text on slides without a heading.
    body_anchor: Anchor = "middle"
    # The separator picture also between two songs of one section (several Hiệp lễ songs).
    separator_between_songs: bool = True
    # Added before and after the Alleluia verse typed for the week ("" for nothing), highlighted
    # like every "Alleluia" (content.framed_alleluia).
    alleluia_opening: str = ""
    alleluia_closing: str = ""

    # --- Geometry --------------------------------------------------------------------

    @property
    def content_width(self) -> float:
        return self.slide_width - self.margins.left - self.margins.right

    def heading_box(self, lines: int, size: float) -> Box:
        height = (lines * size * LINE_HEIGHT) / POINTS_PER_INCH + 2 * self.insets.y
        return Box(self.margins.left, self.margins.top, self.content_width, height, "top")

    def body_box(self) -> Box:
        """The text box of a slide without a heading."""
        height = self.slide_height - self.margins.top - self.margins.bottom
        return Box(self.margins.left, self.margins.top, self.content_width, height, self.body_anchor)

    def body_box_below(self, heading: Box) -> Box:
        """The text box under a section heading."""
        top = heading.y + heading.h
        return Box(self.margins.left, top, self.content_width, self.slide_height - self.margins.bottom - top, "top")

    def full_slide_box(self) -> Box:
        return Box(0, 0, self.slide_width, self.slide_height, "middle")

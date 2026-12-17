"""Template "Thứ 5": the Thursday deck, "THỨ 5.pptx" by default. The Sunday deck (cn.py) is the
same apart from its first slide.

Derived from the choir's own deck "THỨ 5 2B MV.pptx" (see docs/PRESENTATIONS.md):
16:9 slides on dark blue #002060; section headings in yellow Arial Bold 40 pt at the top left;
lyrics in white Arial Bold 80 pt (72 pt at least), justified, 3 pt tighter spacing, choruses in
italics; the parish logo between sections, but not between Đáp ca and Alleluia; a cover
slide with the week's title, edited by hand (over the picture uploaded for it, if any). The
Alleluia verse is sung between "Alleluia! Alleluia!" and "Alleluia!", added to what is typed (v3).
"""

from .base import COVER, SEPARATOR, Cover, PresentationTemplate, Separator, TextStyle

BLUE = "002060"
WHITE = "FFFFFF"
YELLOW = "FFFF00"

TEMPLATE = PresentationTemplate(
    id="THU_NAM",
    version="THU_NAM_v3",
    file_name="THỨ 5.pptx",
    title="THỨ 5",
    structure=(
        COVER,
        "nhap_le",
        SEPARATOR,
        "dap_ca",
        "alleluia",
        SEPARATOR,
        "dang_le",
        SEPARATOR,
        "hiep_le",
        SEPARATOR,
        "ket_le",
    ),
    background=BLUE,
    heading=TextStyle(size=40, min_size=28, color=YELLOW, align="left"),
    lyrics=TextStyle(size=80, min_size=72, color=WHITE, char_spacing=-3),
    psalm=TextStyle(size=80, min_size=72, color=WHITE),
    alleluia=TextStyle(size=80, min_size=72, color=WHITE, char_spacing=-3),
    alleluia_highlight=YELLOW,
    alleluia_opening="Alleluia! Alleluia!",
    alleluia_closing="Alleluia!",
    cover=Cover(
        lines=("THỨ NĂM TUẦN …", "MÙA …", "NĂM …"),
        style=TextStyle(size=80, color=YELLOW, align="center"),
        note="Sửa tiêu đề tuần (Thứ Năm Tuần …, Mùa …, Năm …) trước khi trình chiếu.",
    ),
    separator=Separator(image="separator.png", background=WHITE),
)

"""Template "CN": the Sunday deck, CN.pptx.

Derived from the choir's own deck "CN 1B MV (15h).pptx" (see docs/PRESENTATIONS.md). Same look
as the Thursday deck, with two differences found in the reference: section headings are
36 pt, and the parish logo also separates Đáp ca from Alleluia. The Sunday cover is a picture
chosen every week; the generated cover slide holds an editable title to replace it.
"""

from .base import COVER, SEPARATOR, Cover, PresentationTemplate, Separator, TextStyle

BLUE = "002060"
WHITE = "FFFFFF"
YELLOW = "FFFF00"

TEMPLATE = PresentationTemplate(
    id="CN",
    version="CN_v1",
    file_name="CN.pptx",
    title="CN",
    structure=(
        COVER,
        "nhap_le",
        SEPARATOR,
        "dap_ca",
        SEPARATOR,
        "alleluia",
        SEPARATOR,
        "dang_le",
        SEPARATOR,
        "hiep_le",
        SEPARATOR,
        "ket_le",
    ),
    background=BLUE,
    heading=TextStyle(size=36, min_size=28, color=YELLOW, align="left"),
    lyrics=TextStyle(size=80, min_size=72, color=WHITE, char_spacing=-3),
    psalm=TextStyle(size=80, min_size=72, color=WHITE),
    alleluia=TextStyle(size=80, min_size=72, color=WHITE, char_spacing=-3),
    alleluia_highlight=YELLOW,
    cover=Cover(
        lines=("CHÚA NHẬT …", "MÙA …", "NĂM …"),
        style=TextStyle(size=80, color=YELLOW, align="center"),
        note="Thay trang bìa bằng hình hoặc tiêu đề Chúa Nhật của tuần trước khi trình chiếu.",
    ),
    separator=Separator(image="separator.png", background=WHITE),
)

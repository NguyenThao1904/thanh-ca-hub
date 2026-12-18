"""Template "CN": the Sunday deck, "CN 1B MV.pptx" by default.

The same as the Thursday deck (thu_nam.py) except
- the first slide, which is empty: the Sunday cover is a picture chosen every week, uploaded in
  the form as the slide's background;
- the parish logo between Đáp ca and Alleluia (v4), as in the choir's Sunday decks.
"""

from dataclasses import replace

from .base import SEPARATOR, Cover
from .thu_nam import TEMPLATE as THU_NAM


def _separator_before_alleluia(structure: tuple) -> tuple:
    at = structure.index("alleluia")
    return (*structure[:at], SEPARATOR, *structure[at:])


TEMPLATE = replace(
    THU_NAM,
    id="CN",
    version="CN_v4",
    day_name="CN",
    title="CN",
    structure=_separator_before_alleluia(THU_NAM.structure),
    cover=Cover(lines=(), style=THU_NAM.cover.style, note=""),
)

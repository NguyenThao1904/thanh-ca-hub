"""Template "CN": the Sunday deck, "CN.pptx" by default.

The same as the Thursday deck (thu_nam.py) except the first slide, which is empty: the Sunday
cover is a picture chosen every week, uploaded in the form as the slide's background.
"""

from dataclasses import replace

from .base import Cover
from .thu_nam import TEMPLATE as THU_NAM

TEMPLATE = replace(
    THU_NAM,
    id="CN",
    version="CN_v2",
    file_name="CN.pptx",
    title="CN",
    cover=Cover(lines=(), style=THU_NAM.cover.style, note=""),
)

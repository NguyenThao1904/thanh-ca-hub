"""The two weekly templates. To change a template, edit its file and raise its version (THU_NAM_v3 ...)."""

from __future__ import annotations

from typing import Literal

from .base import PresentationTemplate
from .cn import TEMPLATE as CN
from .thu_nam import TEMPLATE as THU_NAM

PresentationType = Literal["THU_NAM", "CN"]
PRESENTATION_TYPES: tuple[PresentationType, ...] = ("THU_NAM", "CN")
TEMPLATES: dict[str, PresentationTemplate] = {THU_NAM.id: THU_NAM, CN.id: CN}


def get_template(presentation_type: str) -> PresentationTemplate:
    return TEMPLATES[presentation_type]


__all__ = [
    "CN",
    "PRESENTATION_TYPES",
    "TEMPLATES",
    "THU_NAM",
    "PresentationTemplate",
    "PresentationType",
    "get_template",
]

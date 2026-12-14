"""Writes thanhca/presentation/arial_metrics.json: advance widths of Arial Bold and Arial Bold Italic.

The PowerPoint generator measures text with these widths to choose a font size that fits
(see thanhca/presentation/fit.py), so the server needs no fonts installed. Widths are in font
units (2048 per em), for the characters Vietnamese lyrics use: ASCII, Latin-1, the Vietnamese
letters and common punctuation. Precomposed letters with a horn (ơ, ư) are wider than their
base letter, so every letter is measured.

Run on a machine with the Arial fonts (Windows: C:/Windows/Fonts):

    uv run python scripts/extract_arial_metrics.py [fonts folder]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import ImageFont

UNITS_PER_EM = 2048
FONTS = {"bold": "arialbd.ttf", "boldItalic": "arialbi.ttf"}


def characters() -> list[str]:
    codes = set(range(0x20, 0x7F)) | {0xA0} | set(range(0xC0, 0x100))
    codes |= {0x102, 0x103, 0x110, 0x111, 0x128, 0x129, 0x168, 0x169, 0x1A0, 0x1A1, 0x1AF, 0x1B0}
    codes |= set(range(0x1EA0, 0x1EFA))
    codes |= {0xB7, 0x2010, 0x2011, 0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D, 0x2022, 0x2026, 0x2032, 0x2033}
    return [chr(code) for code in sorted(codes)]


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "C:/Windows/Fonts")
    result: dict[str, object] = {"unitsPerEm": UNITS_PER_EM, "source": "Arial (Monotype), advance widths"}
    for key, file_name in FONTS.items():
        # At a size of one em in pixels, an advance in pixels equals the advance in font units.
        font = ImageFont.truetype(str(folder / file_name), size=UNITS_PER_EM)
        result[key] = {char: round(font.getlength(char)) for char in characters()}
    target = Path(__file__).resolve().parent.parent / "thanhca" / "presentation" / "arial_metrics.json"
    target.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {target} ({len(characters())} characters per font)")


if __name__ == "__main__":
    main()

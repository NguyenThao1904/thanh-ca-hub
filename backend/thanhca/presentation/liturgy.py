"""The week of the liturgical year a deck is made for: its week number, year (A, B, C) and season.

They make the usual file name ("Thứ Năm 1B MV", "CN 1B MV") and the title of the Thursday deck's
first slide ("THỨ NĂM TUẦN I / MÙA VỌNG / NĂM B"). Each part is optional: a part not given is
left out of the name and shown as "…" on the first slide, to be typed in PowerPoint.
"""

from __future__ import annotations

from dataclasses import dataclass

# The seasons by the code used in the choir's file names. The web app has the same list
# (frontend/src/lib/presentations.ts).
SEASONS = {
    "MV": "Mùa Vọng",
    "GS": "Mùa Giáng Sinh",
    "MC": "Mùa Chay",
    "PS": "Mùa Phục Sinh",
    "TN": "Mùa Thường Niên",
}
LITURGICAL_YEARS = ("A", "B", "C")
# Thường Niên has 34 weeks; the other seasons fewer.
MAX_WEEK = 34
# Shown on the first slide for a part not given.
MISSING = "…"

_ROMAN = ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))


def roman(number: int) -> str:
    """1 -> "I", 4 -> "IV", 34 -> "XXXIV" (weeks only go up to 34)."""
    result = ""
    for value, letters in _ROMAN:
        count, number = divmod(number, value)
        result += letters * count
    return result


@dataclass(frozen=True)
class LiturgicalWeek:
    number: int | None = None
    year: str | None = None
    season: str | None = None

    @property
    def complete(self) -> bool:
        return self.number is not None and self.year is not None and self.season is not None

    def code(self) -> str:
        """As in the choir's file names: "1B MV"; the parts given only."""
        first = f"{self.number or ''}{self.year or ''}"
        return " ".join(part for part in (first, self.season or "") if part)

    def cover_values(self) -> dict[str, str]:
        """The values of the first slide's lines ("{week}", "{season}", "{year}")."""
        season = SEASONS.get(self.season or "")
        return {
            "week": roman(self.number) if self.number else MISSING,
            "season": season.upper() if season else f"MÙA {MISSING}",
            "year": self.year or MISSING,
        }


def deck_name(day_name: str, week: LiturgicalWeek) -> str:
    """The usual name of a deck, without ".pptx": "Thứ Năm 1B MV", or "Thứ Năm" alone."""
    return f"{day_name} {week.code()}".strip()

"""Request and response bodies (JSON uses camelCase).

Input validators raise errors whose type is a translation key (errors.titleRequired,
errors.pageRange, ...), so the web app can show the message next to the right field.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationInfo, field_validator
from pydantic.alias_generators import to_camel
from pydantic_core import PydanticCustomError

from .models import MAX_BINDERS, MAX_HIEP_LE_SONGS, MAX_PAGE, MAX_SEQUENCE, MAX_SONG_NUMBER
from .presentation.liturgy import LITURGICAL_YEARS, MAX_WEEK, SEASONS
from .security import PASSWORD_MAX, PASSWORD_MIN
from .text import clean_line, clean_lyrics, clean_text, fold, nfc

MAX_IMAGES_PER_SONG = 40
SORT_OPTIONS = (
    "relevance",
    "location",
    "number_asc",
    "number_desc",
    "title_asc",
    "title_desc",
    "created_desc",
    "updated_desc",
)
SortOption = Literal[
    "relevance", "location", "number_asc", "number_desc", "title_asc", "title_desc", "created_desc", "updated_desc"
]


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class InputModel(ApiModel):
    # Missing fields still go through their validator, which reports "required".
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, validate_default=True, extra="ignore")


def _error(key: str) -> PydanticCustomError:
    return PydanticCustomError(key, key)


def _whole_number(low: int, high: int, required: str, invalid: str | None = None, optional: bool = False):
    def validate(value: Any) -> int | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            if optional:
                return None
            raise _error(required)
        if isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
            value = int(value.strip())
        elif isinstance(value, float) and value.is_integer():
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise _error(invalid or required)
        return value

    return BeforeValidator(validate)


def _line(max_length: int, required: str | None = None):
    """A single line of text: NFC, single spaces, trimmed. Empty optional text becomes null."""

    def validate(value: Any) -> str | None:
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise _error("errors.invalidInput")
        value = clean_line(value)
        if not value:
            if required:
                raise _error(required)
            return None
        if len(value) > max_length:
            raise _error("errors.tooLong")
        return value

    return BeforeValidator(validate)


def _multiline(max_length: int):
    def validate(value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise _error("errors.invalidInput")
        value = clean_text(value)
        if len(value) > max_length:
            raise _error("errors.tooLong")
        return value or None

    return BeforeValidator(validate)


def _password(value: Any) -> str:
    if not isinstance(value, str) or len(value) < PASSWORD_MIN:
        raise _error("errors.passwordTooShort")
    if len(value) > PASSWORD_MAX:
        raise _error("errors.passwordTooLong")
    return value


USERNAME_MIN = 3
USERNAME_MAX = 50
_USERNAME = re.compile(rf"[a-z0-9._-]{{{USERNAME_MIN},{USERNAME_MAX}}}")


def username_key(value: str) -> str:
    """How a username is stored and looked up: trimmed, lower-case, accents removed ("Thảo" -> "thao")."""
    return fold(value.strip())


def clean_username(value: Any) -> str:
    """A valid username (see username_key); raises errors.usernameInvalid for anything else."""
    if not isinstance(value, str):
        raise _error("errors.usernameInvalid")
    value = username_key(value)
    if not _USERNAME.fullmatch(value):
        raise _error("errors.usernameInvalid")
    return value


def _role(value: Any) -> str:
    if value not in ("admin", "member"):
        raise _error("errors.invalidInput")
    return value


_CATEGORY_CODE = re.compile(r"[A-ZĐĂÂÊÔƠƯ]{1,6}")


def _category_code(value: Any) -> str:
    """Capital letters only, Vietnamese included: "đc" -> "ĐC"."""
    if not isinstance(value, str):
        raise _error("errors.codeFormat")
    value = re.sub(r"\s+", "", nfc(value)).upper()
    if not _CATEGORY_CODE.fullmatch(value):
        raise _error("errors.codeFormat")
    return value


Password = Annotated[str, BeforeValidator(_password)]
DisplayName = Annotated[str, _line(100, "errors.required")]
Username = Annotated[str, BeforeValidator(clean_username)]


# --- Sessions ------------------------------------------------------------------


class LoginInput(ApiModel):
    username: str = ""
    password: str = ""


class UserOut(ApiModel):
    id: int
    username: str
    display_name: str
    role: str
    is_admin: bool


class AppConfig(ApiModel):
    app_name: str
    default_locale: str
    time_zone: str


class SessionOut(ApiModel):
    config: AppConfig
    user: UserOut | None


class DisplayNameInput(InputModel):
    display_name: DisplayName = None


def _present(value: Any) -> str:
    # Passwords are not cleaned like text; only checked for presence.
    if isinstance(value, str) and value:
        return value
    raise _error("errors.required")


class ChangePasswordInput(InputModel):
    current_password: Annotated[str, BeforeValidator(_present)] = None
    new_password: Password = None
    confirm_password: str | None = None

    @field_validator("confirm_password")
    @classmethod
    def _matches(cls, value: str | None, info: ValidationInfo) -> str | None:
        new_password = info.data.get("new_password")
        if new_password is not None and value != new_password:
            raise _error("errors.passwordsDontMatch")
        return value


# --- Categories ------------------------------------------------------------------


class CategoryInput(InputModel):
    name: Annotated[str, _line(60, "errors.required")] = None
    code: Annotated[str, BeforeValidator(_category_code)] = None
    binder_count: Annotated[int, _whole_number(1, MAX_BINDERS, "errors.binderCount")] = None


class CategoryOut(ApiModel):
    id: int
    name: str
    code: str
    binder_count: int
    sort_order: int
    song_count: int
    max_binder_used: int | None


class MoveInput(ApiModel):
    direction: Literal[-1, 1]


# --- Songs -------------------------------------------------------------------------


class SongInput(InputModel):
    category_id: Annotated[int, _whole_number(1, 2**62, "errors.categoryRequired")] = None
    binder_number: Annotated[int, _whole_number(1, MAX_BINDERS, "errors.binderRequired")] = None
    page_number: Annotated[int, _whole_number(1, MAX_PAGE, "errors.pageRequired", "errors.pageRange")] = None
    song_number: Annotated[int | None, _whole_number(1, MAX_SONG_NUMBER, "errors.songNumberInvalid", optional=True)] = (
        None
    )
    title: Annotated[str, _line(200, "errors.titleRequired")] = None
    composer: Annotated[str | None, _line(200)] = None
    first_sentence: Annotated[str | None, _line(500)] = None
    notes: Annotated[str | None, _multiline(2000)] = None


class SongListItem(ApiModel):
    id: int
    song_number: int | None
    title: str
    composer: str | None
    first_sentence: str | None
    category_id: int
    category_name: str
    category_code: str
    binder_number: int
    page_number: int
    location: str
    created_at: datetime
    updated_at: datetime
    has_pdf: bool
    image_count: int
    has_lyrics: bool = False


class SongPage(ApiModel):
    items: list[SongListItem]
    total: int
    page: int
    page_size: int


class AttachmentOut(ApiModel):
    id: int
    file_type: Literal["pdf", "image"]
    file_name: str
    mime_type: str
    size_bytes: int
    display_order: int = Field(validation_alias="sort_order")
    created_at: datetime


class CategoryRef(ApiModel):
    id: int
    name: str
    code: str
    binder_count: int


# --- Presentation lyrics (docs/PRESENTATIONS.md) ------------------------------------------


class LyricsBlock(ApiModel):
    """A verse or the chorus: its label ("1", "ĐK") and the text of each of its slides."""

    id: str
    label: str
    slides: list[str]


class SongLyrics(ApiModel):
    verses: list[LyricsBlock]
    chorus: LyricsBlock | None


class LyricsBlockInput(ApiModel):
    # Loose on purpose: services/lyrics.py checks the content and reports errors per slide.
    id: str = Field(default="", max_length=40)
    label: str = Field(default="", max_length=200)
    slides: list[str] = Field(default_factory=list, max_length=200)


class SongLyricsInput(ApiModel):
    verses: list[LyricsBlockInput] = Field(default_factory=list, max_length=200)
    chorus: LyricsBlockInput | None = None


class LyricsInput(ApiModel):
    lyrics: SongLyricsInput
    presentation_sequence: list[Annotated[str, Field(max_length=40)]] = Field(default_factory=list, max_length=500)


class LyricsFitInput(LyricsInput):
    # The song's title as typed in the form: the first slide shows it in the section heading.
    title: str = Field(default="", max_length=200)


class SlideFitOut(ApiModel):
    block_id: str
    index: int
    # Font size in points; parts > 1 means the slide will be split into that many slides.
    size: float
    parts: int


class LyricsFit(ApiModel):
    """How each slide will come out in the weekly decks, measured with the generator's own layout."""

    preferred_size: float
    minimum_size: float
    slides: list[SlideFitOut]


class SongDetail(ApiModel):
    id: int
    song_number: int | None
    title: str
    composer: str | None
    first_sentence: str | None
    notes: str | None
    binder_number: int
    page_number: int
    location: str
    created_at: datetime
    updated_at: datetime
    created_by_name: str | None
    updated_by_name: str | None
    category: CategoryRef
    pdf: AttachmentOut | None
    images: list[AttachmentOut]
    has_lyrics: bool = False
    lyrics: SongLyrics | None = None
    presentation_sequence: list[str] | None = None


class LocationCheck(ApiModel):
    taken_by: dict[str, Any] | None
    next_free_page: int


class UploadOut(ApiModel):
    id: int
    file_type: str
    file_name: str
    mime_type: str
    size_bytes: int


class ImageRef(ApiModel):
    """An image to keep (id of an existing image) or to add (id of a finished upload)."""

    id: int | None = None
    upload_id: int | None = None


class PdfChange(ApiModel):
    remove: bool = False
    upload_id: int | None = None


class FileChanges(ApiModel):
    # The complete, ordered list of images; null leaves the images as they are.
    images: list[ImageRef] | None = Field(default=None, max_length=MAX_IMAGES_PER_SONG)
    remove_image_ids: list[int] = Field(default_factory=list, max_length=500)
    # null: unchanged; {"remove": true}; or {"uploadId": 12} to add or replace the PDF.
    pdf: PdfChange | None = None


# --- Weekly PowerPoint decks (docs/PRESENTATIONS.md) ------------------------------------

PresentationTypeName = Literal["THU_NAM", "CN"]
MAX_WEEKLY_TEXT = 3000
MAX_WEEKLY_LINES = 40


def _weekly_text(value: Any) -> str:
    """Đáp ca and Alleluia as typed for the week: line breaks kept, spaces cleaned."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _error("errors.invalidInput")
    value = clean_lyrics(value)
    if len(value) > MAX_WEEKLY_TEXT or value.count("\n") >= MAX_WEEKLY_LINES:
        raise _error("errors.tooLong")
    return value


_optional_id = _whole_number(1, 2**62, "errors.invalidInput", optional=True)


def _song_list(value: Any) -> list[int | None]:
    """The Hiệp lễ songs in the order they are sung. An empty place (null) is kept, so the form
    can say which one is still to choose. A single id (the form before several songs) is one song."""
    if value is None:
        return []
    if not isinstance(value, list):
        value = [value]
    if len(value) > MAX_HIEP_LE_SONGS:
        raise _error("errors.invalidInput")
    return [_optional_id.func(item) for item in value]


# The song sections of the API ("nhapLe") and of the database ("nhap_le").
_SONG_SECTION_OF = {to_camel(section): section for section in ("nhap_le", "dang_le", "hiep_le", "ket_le")}


def _sequence(value: Any) -> list[str] | None:
    """The verses and choruses of a song in the order sung this week (block ids, e.g. "verse_1",
    "chorus"); None for the song's own order. Ids the song does not have are left out later."""
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > MAX_SEQUENCE:
        raise _error("errors.invalidInput")
    if not all(isinstance(item, str) and 0 < len(item.strip()) <= 40 for item in value):
        raise _error("errors.invalidInput")
    return [item.strip() for item in value]


def _sequences(value: Any) -> dict[str, list[list[str] | None]]:
    """The order of each song this week, by section and in the order of its songs:
    {"dangLe": [["verse_1", "chorus"]], "hiepLe": [null, ["chorus", "verse_2"]]}."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _error("errors.invalidInput")
    sequences: dict[str, list[list[str] | None]] = {}
    for field, orders in value.items():
        section = _SONG_SECTION_OF.get(field)
        if section is None or orders is None:
            continue
        if not isinstance(orders, list) or len(orders) > MAX_HIEP_LE_SONGS:
            raise _error("errors.invalidInput")
        sequences[section] = [_sequence(order) for order in orders]
    return sequences


SongSlot = Annotated[int | None, _optional_id]
SongList = Annotated[list[int | None], BeforeValidator(_song_list)]
WeeklyText = Annotated[str, BeforeValidator(_weekly_text)]
SongSequences = Annotated[dict[str, list[list[str] | None]], BeforeValidator(_sequences)]


class WeeklyInput(InputModel):
    """One week's input, in the order of the Mass. Songs are ids; nothing about the week is asked."""

    nhap_le: SongSlot = None
    dap_ca_title: Annotated[str | None, _line(200)] = None
    dap_ca_text: WeeklyText = ""
    alleluia_text: WeeklyText = ""
    dang_le: SongSlot = None
    hiep_le: SongList = Field(default_factory=list)
    ket_le: SongSlot = None
    # The songs sung in an order of their own this week ("Thứ tự hát"), each section's list in
    # the order of its songs; a song left out or null follows its own order.
    sequences: SongSequences = Field(default_factory=dict)

    def song_ids(self, section: str) -> list[int | None]:
        """The songs of a section in the order they are sung (several only at Hiệp lễ)."""
        value = getattr(self, section)
        if isinstance(value, list):
            return list(value)
        return [] if value is None else [value]

    def sequence(self, section: str, position: int) -> list[str] | None:
        """The order chosen this week for the song at this place of the section, if any."""
        orders = self.sequences.get(section) or []
        return orders[position] if position < len(orders) else None


_FILE_NAME_FORBIDDEN = re.compile(r'[\\/:*?"<>|]+')
# Names Windows cannot give a file, whatever the extension.
_RESERVED_FILE_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{n}" for n in range(1, 10)),
    *(f"LPT{n}" for n in range(1, 10)),
}
MAX_DECK_NAME = 100


def _deck_name(value: Any) -> str | None:
    """The name of a generated deck, without ".pptx": characters that files cannot have become
    "-". Empty means the default name ("THỨ 5", "CN")."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise _error("errors.invalidInput")
    name = clean_line(value)
    if name.lower().endswith(".pptx"):
        name = name[:-5]
    name = clean_line(_FILE_NAME_FORBIDDEN.sub("-", "".join(char for char in name if char.isprintable())))
    name = name.strip(" .")
    if not name:
        return None
    if len(name) > MAX_DECK_NAME:
        raise _error("errors.tooLong")
    return f"{name}_" if name.upper() in _RESERVED_FILE_NAMES else name


def _choice(options: Iterable[str]):
    """One of a few codes, upper-case ("b" -> "B"); empty for none."""
    allowed = set(options)

    def validate(value: Any) -> str | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if not isinstance(value, str) or value.strip().upper() not in allowed:
            raise _error("errors.invalidInput")
        return value.strip().upper()

    return BeforeValidator(validate)


class GenerateInput(WeeklyInput):
    """The week's input (flat, so each mistake is reported on its own field), plus the deck to build:
    Thứ 5 or CN, the week of the liturgical year (for the usual file name and the Thursday title),
    its file name and the picture of its first slide."""

    # Empty for a new week; the id of a saved week to update it and generate again.
    presentation_id: int | None = None
    presentation_type: PresentationTypeName
    week_number: Annotated[int | None, _whole_number(1, MAX_WEEK, "errors.weekNumber", optional=True)] = None
    liturgical_year: Annotated[str | None, _choice(LITURGICAL_YEARS)] = None
    season: Annotated[str | None, _choice(SEASONS)] = None
    # Empty for the usual name: the day and the week ("Thứ Năm 1B MV").
    file_name: Annotated[str | None, BeforeValidator(_deck_name)] = None
    cover_image_id: Annotated[int | None, _optional_id] = None


class DraftInput(GenerateInput):
    """The same as GenerateInput, saved as it is ("Lưu nháp"): the week may be incomplete (empty
    places and deleted songs are left out) and nothing is built."""


class SongRef(ApiModel):
    id: int
    title: str
    location: str
    composer: str | None
    has_lyrics: bool


class PresentationWarning(ApiModel):
    key: str
    params: dict[str, Any] = Field(default_factory=dict)


class GenerationOut(ApiModel):
    id: int
    presentation_id: int
    batch: str
    presentation_type: PresentationTypeName
    template_version: str
    revision: int
    status: Literal["succeeded", "failed"]
    file_name: str
    size_bytes: int | None
    slide_count: int | None
    warnings: list[PresentationWarning]
    error_message: str | None
    created_at: datetime
    created_by_name: str | None
    # Built from the week's input as it is now (not from an earlier version of it).
    current: bool
    # The background picture of the first slide, if any.
    cover_image_id: int | None


class PresentationImageOut(ApiModel):
    """A picture for the first slide, as prepared (cropped to 16:9)."""

    id: int
    file_name: str
    width: int
    height: int
    size_bytes: int


class WeeklyPresentationOut(ApiModel):
    id: int
    revision: int
    nhap_le: SongRef | None
    dap_ca_title: str
    dap_ca_text: str
    alleluia_text: str
    dang_le: SongRef | None
    # In the order they are sung.
    hiep_le: list[SongRef]
    ket_le: SongRef | None
    # The order of the songs sung in an order of their own this week, by section ("nhapLe", ...),
    # each list in the order of that section's songs; null: the song's own order.
    sequences: dict[str, list[list[str] | None]]
    created_at: datetime
    updated_at: datetime
    created_by_name: str | None
    updated_by_name: str | None
    # The deck last made or saved with the draft: Thứ 5 or CN, its file name (without ".pptx";
    # null for the usual name) and the first slide's picture. Null for weeks saved before drafts.
    presentation_type: PresentationTypeName | None
    file_name: str | None
    cover_image_id: int | None
    # The week of the liturgical year: 1-34, "A"/"B"/"C", a season code ("MV"); each may be null.
    week_number: int | None
    liturgical_year: str | None
    season: str | None
    # Newest first.
    generations: list[GenerationOut]


class PresentationDraft(ApiModel):
    """A week whose input, as saved, has no PowerPoint file yet: a new week saved as a draft, or
    a week changed since its files were made."""

    id: int
    updated_at: datetime
    updated_by_name: str | None
    presentation_type: PresentationTypeName | None
    file_name: str | None
    # The week of the liturgical year, for the usual file name ("Thứ Năm 1B MV").
    week_number: int | None
    liturgical_year: str | None
    season: str | None
    # The titles of the songs chosen so far, in the order of the Mass.
    songs: list[str]
    # Files were made from an earlier version of the input.
    has_files: bool


class PresentationDrafts(ApiModel):
    # Most recently saved first; at most MAX_DRAFTS_LISTED of `total`.
    items: list[PresentationDraft]
    total: int


class GenerationBatch(ApiModel):
    """The files of one click ("Tạo slide thứ 5", "Tạo slide CN" or "Tạo cả 2")."""

    batch: str
    presentation_id: int
    created_at: datetime
    created_by_name: str | None
    # What the files were built from: {"songs": {"nhapLe": [{"id", "title", "location"}], ...},
    # "dapCaTitle", "dapCaText", "alleluiaText"}, each section a list in the order sung
    # (files made before several Hiệp lễ songs were possible have one object per section).
    inputs: dict[str, Any]
    generations: list[GenerationOut]


class GenerationHistory(ApiModel):
    items: list[GenerationBatch]
    total: int
    page: int
    page_size: int


class ImportSourceSlide(ApiModel):
    """A slide of the imported file, as read, and where it went."""

    number: int
    text: str
    label: str | None
    role: Literal["lyrics", "title"]
    block_id: str | None


class ImportSegment(ApiModel):
    """One song found in the file (a weekly deck has several)."""

    index: int
    section: str | None
    title: str | None
    first_slide: int
    last_slide: int
    lyrics: SongLyrics
    presentation_sequence: list[str]
    slides: list[ImportSourceSlide]
    warnings: list[PresentationWarning]


class PresentationImport(ApiModel):
    """A proposal read from an old PowerPoint file. Nothing is saved until the admin saves the editor."""

    file_name: str
    slide_count: int
    segments: list[ImportSegment]
    suggested_segment: int
    warnings: list[PresentationWarning]


# --- History, statistics, users -------------------------------------------------------


class AuditEntry(ApiModel):
    id: int
    created_at: datetime
    actor_name: str | None
    action: str
    entity_type: str
    song_id: int | None
    summary: str | None
    details: dict[str, Any]
    # The song still exists, so its name can link to it.
    song_exists: bool = False


class AuditPage(ApiModel):
    items: list[AuditEntry]
    total: int
    page: int
    page_size: int


class LibraryStats(ApiModel):
    total_songs: int
    total_categories: int
    songs_with_pdf: int
    songs_without_pdf: int
    songs_with_images: int


class ManagedUser(ApiModel):
    id: int
    username: str
    display_name: str
    role: str
    is_active: bool
    last_sign_in_at: datetime | None
    created_at: datetime


class NewUserInput(InputModel):
    display_name: DisplayName = None
    username: Username = None
    role: Annotated[str, BeforeValidator(_role)] = "member"
    password: Password = None


class UpdateUserInput(InputModel):
    display_name: DisplayName = None
    username: Username = None
    role: Annotated[str, BeforeValidator(_role)] = None


class PasswordInput(InputModel):
    password: Password = None


class ActiveInput(ApiModel):
    active: bool

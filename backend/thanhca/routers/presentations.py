"""Weekly PowerPoint decks ("Tạo PowerPoint"). Admins only: these are the choir's official files."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Response, UploadFile
from sqlalchemy import select

from ..deps import AdminUser, DbSession, SettingsDep, StorageDep
from ..errors import AppError, not_found
from ..files import MAX_IMAGE_BYTES, MAX_IMPORT_BYTES, PPTX_MIME_TYPE, clean_file_name, format_megabytes
from ..models import Song
from ..presentation import legacy
from ..presentation.templates import TEMPLATES
from ..schemas import (
    DraftInput,
    GenerateInput,
    GenerationHistory,
    ImportSegment,
    ImportSourceSlide,
    LyricsFit,
    LyricsFitInput,
    PresentationDrafts,
    PresentationImageOut,
    PresentationImport,
    PresentationWarning,
    SongLyrics,
    WeeklyPresentationOut,
)
from ..services import lyrics, presentations

router = APIRouter(prefix="/api", tags=["presentations"])


@router.post("/presentations/generate", response_model=WeeklyPresentationOut)
def generate(
    body: GenerateInput, admin: AdminUser, db: DbSession, storage: StorageDep, settings: SettingsDep
) -> WeeklyPresentationOut:
    """Saves the week's input, then builds the deck asked for (Thứ 5 or CN) with its file name and
    first-slide picture. A deck that fails is reported in its generation entry (status "failed")."""
    presentation = presentations.generate(db, storage, settings, admin, body)
    return presentations.presentation_out(db, presentation)


@router.post("/presentations/draft", response_model=WeeklyPresentationOut)
def save_draft(body: DraftInput, admin: AdminUser, db: DbSession) -> WeeklyPresentationOut:
    """Saves the week as it is, complete or not, with the deck settings ("Lưu nháp"; the form also
    saves on its own when it is left or not used for 3 minutes). Builds nothing."""
    presentation = presentations.save_draft(db, admin, body)
    return presentations.presentation_out(db, presentation)


@router.get("/presentations/drafts", response_model=PresentationDrafts)
def drafts(_admin: AdminUser, db: DbSession) -> PresentationDrafts:
    """Weeks saved without a PowerPoint file for their input as it is now, most recent first."""
    return presentations.drafts(db)


@router.get("/presentations/history", response_model=GenerationHistory)
def history(
    _admin: AdminUser,
    db: DbSession,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=100)] = 20,
) -> GenerationHistory:
    return presentations.generation_history(db, page, page_size)


@router.get("/presentations/{presentation_id}", response_model=WeeklyPresentationOut)
def get_presentation(presentation_id: int, _admin: AdminUser, db: DbSession) -> WeeklyPresentationOut:
    return presentations.presentation_out(db, presentations.load_presentation(db, presentation_id))


@router.delete("/presentations/{presentation_id}", status_code=204)
def delete_presentation(presentation_id: int, admin: AdminUser, db: DbSession, storage: StorageDep) -> Response:
    presentations.delete_presentation(db, storage, admin, presentation_id)
    return Response(status_code=204)


@router.get("/presentations/{presentation_id}/files/{generation_id}")
def download_file(
    presentation_id: int, generation_id: int, _admin: AdminUser, db: DbSession, storage: StorageDep
) -> Response:
    generation = presentations.generated_file(db, presentation_id, generation_id)
    response = storage.response(
        generation.storage_key or "", content_type=PPTX_MIME_TYPE, file_name=generation.file_name, download=True
    )
    if response.status_code == 404:
        raise not_found()
    return response


@router.post("/presentation-images", response_model=PresentationImageOut, status_code=201)
def upload_cover_image(
    admin: AdminUser, db: DbSession, storage: StorageDep, file: Annotated[UploadFile, File()]
) -> PresentationImageOut:
    """A picture for the first slide of a deck (its background), cropped to 16:9 and stored. It is
    kept when a deck is generated with it, otherwise removed after a day."""
    name = clean_file_name(file.filename, "picture.jpg")
    data = file.file.read(MAX_IMAGE_BYTES + 1)
    # Both templates have the same background: it fills the transparent parts of a picture.
    background = TEMPLATES["THU_NAM"].background
    image = presentations.upload_cover_image(db, storage, admin, name, data, background)
    return PresentationImageOut.model_validate(image)


@router.get("/presentation-images/{image_id}")
def get_cover_image(image_id: int, _admin: AdminUser, db: DbSession, storage: StorageDep) -> Response:
    image = presentations.cover_image(db, image_id)
    response = storage.response(image.storage_key, content_type="image/jpeg", file_name=image.file_name, download=False)
    if response.status_code == 404:
        raise not_found()
    return response


@router.post("/presentation-fit", response_model=LyricsFit)
def measure_lyrics(body: LyricsFitInput, _admin: AdminUser) -> LyricsFit:
    """How the lyrics in the editor will fit on the slides (font size, splitting), measured with
    the generator's own layout. Saves nothing."""
    return lyrics.measure(body)


@router.post("/presentation-import", response_model=PresentationImport)
def import_presentation(
    _admin: AdminUser,
    db: DbSession,
    file: Annotated[UploadFile, File()],
    song_id: Annotated[int | None, Form(alias="songId")] = None,
    title: Annotated[str | None, Form(max_length=200)] = None,
) -> PresentationImport:
    """Reads the lyrics out of an old PowerPoint file and returns them as a proposal for the
    lyrics editor. The file is read in memory and discarded; nothing is saved. The song's title
    (as typed in the form, or of the song `songId`) picks the right song in a file with several."""
    name = clean_file_name(file.filename, "slides.pptx")
    data = file.file.read(MAX_IMPORT_BYTES + 1)
    if len(data) > MAX_IMPORT_BYTES:
        raise AppError(413, "errors.fileTooLarge", params={"name": name, "size": format_megabytes(MAX_IMPORT_BYTES)})
    if not (title and title.strip()) and song_id is not None:
        title = db.scalar(select(Song.title).where(Song.id == song_id))
    try:
        deck = legacy.read_legacy_deck(data, title, name)
    except legacy.LegacyFileError as error:
        raise AppError(422, error.key, params={"name": name, **error.params}) from None
    return PresentationImport(
        file_name=name,
        slide_count=deck.slide_count,
        segments=[
            ImportSegment(
                index=index,
                section=segment.section,
                title=segment.title,
                first_slide=segment.first_slide,
                last_slide=segment.last_slide,
                lyrics=SongLyrics.model_validate(segment.lyrics),
                presentation_sequence=segment.sequence,
                slides=[
                    ImportSourceSlide(
                        number=slide.number,
                        text=slide.text,
                        label=slide.label,
                        role=slide.role,  # type: ignore[arg-type]
                        block_id=slide.block_id,
                    )
                    for slide in segment.slides
                ],
                warnings=[PresentationWarning.model_validate(warning) for warning in segment.warnings],
            )
            for index, segment in enumerate(deck.segments)
        ],
        suggested_segment=deck.suggested,
        warnings=[PresentationWarning.model_validate(warning) for warning in deck.warnings],
    )

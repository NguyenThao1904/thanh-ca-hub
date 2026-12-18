"""Weekly PowerPoint decks: the week's input, drafts, generation, history, downloads and the
pictures of the first slide.

Each click builds one deck, Thứ 5 or CN (the two differ only in their first slide), from the
week's input as saved, with the file name and first-slide picture chosen for it. A deck that
fails is recorded as failed and can be generated again with the same choices.

A draft ("Lưu nháp", also saved by the form on its own) keeps the week as it is, complete or not,
with the deck settings; the week is checked when a deck is made from it.
"""

from __future__ import annotations

import io
import logging
import secrets
from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, undefer

from .. import audit
from ..config import Settings
from ..errors import AppError, not_found
from ..files import MAX_IMAGE_BYTES, PPTX_MIME_TYPE, format_megabytes, new_cover_image_key, new_presentation_key
from ..location import format_location
from ..models import (
    Category,
    PresentationGeneration,
    PresentationImage,
    Song,
    User,
    WeeklyPresentation,
    WeeklyPresentationSong,
    utcnow,
)
from ..presentation.content import SongContent, WeeklyContent, resolve_slides
from ..presentation.images import CoverImageError, prepare_cover_image
from ..presentation.liturgy import LiturgicalWeek, deck_name
from ..presentation.render import bundled_asset, render_presentation
from ..presentation.templates import get_template
from ..presentation.templates.base import SONG_SECTIONS
from ..schemas import (
    DraftInput,
    GenerateInput,
    GenerationBatch,
    GenerationHistory,
    GenerationOut,
    PresentationDraft,
    PresentationDrafts,
    PresentationWarning,
    SongRef,
    WeeklyInput,
    WeeklyPresentationOut,
)
from ..storage import Storage
from .lyrics import MAX_TOTAL_SLIDES
from .songs import PENDING_UPLOAD_LIFETIME

logger = logging.getLogger(__name__)

# Field names of the song slots in the API (and in error messages).
SONG_FIELDS = {"nhap_le": "nhapLe", "dang_le": "dangLe", "hiep_le": "hiepLe", "ket_le": "ketLe"}
# The drafts listed on the page, most recently saved first.
MAX_DRAFTS_LISTED = 20


def asset_path(settings: Settings, name: str) -> Path:
    """A fixed picture of the templates (the separator logo). A file with the same name in
    DATA_DIR/presentation replaces the bundled one, so the logo can change without a release."""
    custom = settings.data_dir / "presentation" / name
    return custom if custom.is_file() else bundled_asset(name)


# --- Reading ----------------------------------------------------------------------------


def load_presentation(db: Session, presentation_id: int) -> WeeklyPresentation:
    presentation = db.scalar(
        select(WeeklyPresentation)
        .where(WeeklyPresentation.id == presentation_id)
        .options(
            selectinload(WeeklyPresentation.generations).selectinload(PresentationGeneration.creator),
            selectinload(WeeklyPresentation.creator),
            selectinload(WeeklyPresentation.updater),
            selectinload(WeeklyPresentation.more_songs),
        )
        .execution_options(populate_existing=True)
    )
    if presentation is None:
        raise not_found()
    return presentation


def _song_refs(db: Session, ids: Iterable[int | None]) -> dict[int, SongRef]:
    wanted = {song_id for song_id in ids if song_id is not None}
    if not wanted:
        return {}
    rows = db.execute(
        select(
            Song.id,
            Song.title,
            Song.composer,
            Song.binder_number,
            Song.page_number,
            Category.code,
            Song.lyrics.is_not(None).label("has_lyrics"),
        )
        .join(Category, Song.category_id == Category.id)
        .where(Song.id.in_(wanted))
    )
    return {
        row.id: SongRef(
            id=row.id,
            title=row.title,
            location=format_location(row.code, row.binder_number, row.page_number),
            composer=row.composer,
            has_lyrics=bool(row.has_lyrics),
        )
        for row in rows
    }


def generation_out(generation: PresentationGeneration, current_revision: int) -> GenerationOut:
    return GenerationOut(
        id=generation.id,
        presentation_id=generation.presentation_id,
        batch=generation.batch,
        presentation_type=generation.presentation_type,  # type: ignore[arg-type]
        template_version=generation.template_version,
        revision=generation.revision,
        status=generation.status,  # type: ignore[arg-type]
        file_name=generation.file_name,
        size_bytes=generation.size_bytes,
        slide_count=generation.slide_count,
        warnings=[PresentationWarning.model_validate(warning) for warning in generation.warnings or []],
        error_message=generation.error_message,
        created_at=generation.created_at,
        created_by_name=generation.creator.display_name if generation.creator else None,
        current=generation.revision == current_revision,
        cover_image_id=generation.cover_image_id,
    )


def presentation_out(db: Session, presentation: WeeklyPresentation) -> WeeklyPresentationOut:
    ids = {section: presentation.song_ids(section) for section in SONG_SECTIONS}
    refs = _song_refs(db, (song_id for section_ids in ids.values() for song_id in section_ids))

    def section_refs(section: str) -> list[SongRef]:
        return [refs[song_id] for song_id in ids[section] if song_id in refs]

    def ref(section: str) -> SongRef | None:
        return next(iter(section_refs(section)), None)

    return WeeklyPresentationOut(
        id=presentation.id,
        revision=presentation.revision,
        nhap_le=ref("nhap_le"),
        dap_ca_title=presentation.dap_ca_title,
        dap_ca_text=presentation.dap_ca_text,
        alleluia_text=presentation.alleluia_text,
        dang_le=ref("dang_le"),
        hiep_le=section_refs("hiep_le"),
        ket_le=ref("ket_le"),
        sequences={
            SONG_FIELDS[section]: [
                presentation.song_sequence(section, song_id) for song_id in ids[section] if song_id in refs
            ]
            for section in SONG_SECTIONS
        },
        created_at=presentation.created_at,
        updated_at=presentation.updated_at,
        created_by_name=presentation.creator.display_name if presentation.creator else None,
        updated_by_name=presentation.updater.display_name if presentation.updater else None,
        presentation_type=presentation.presentation_type,  # type: ignore[arg-type]
        file_name=presentation.file_name,
        cover_image_id=presentation.cover_image_id,
        week_number=presentation.week_number,
        liturgical_year=presentation.liturgical_year,
        season=presentation.season,
        generations=[generation_out(generation, presentation.revision) for generation in presentation.generations],
    )


def generation_history(db: Session, page: int, page_size: int) -> GenerationHistory:
    """Everything generated, newest first, one entry per click."""
    batches = (
        select(PresentationGeneration.batch, func.max(PresentationGeneration.id).label("last_id"))
        .group_by(PresentationGeneration.batch)
        .subquery()
    )
    total = db.scalar(select(func.count()).select_from(batches)) or 0
    page_batches = list(
        db.scalars(
            select(batches.c.batch)
            .order_by(batches.c.last_id.desc())
            .limit(page_size)
            .offset((max(page, 1) - 1) * page_size)
        )
    )
    generations = db.scalars(
        select(PresentationGeneration)
        .where(PresentationGeneration.batch.in_(page_batches))
        .options(selectinload(PresentationGeneration.creator), selectinload(PresentationGeneration.presentation))
        .order_by(PresentationGeneration.id)
    ).all()
    grouped: dict[str, list[PresentationGeneration]] = {batch: [] for batch in page_batches}
    for generation in generations:
        grouped[generation.batch].append(generation)
    items = []
    for batch, files in grouped.items():
        if not files:
            continue
        first = files[0]
        items.append(
            GenerationBatch(
                batch=batch,
                presentation_id=first.presentation_id,
                created_at=first.created_at,
                created_by_name=first.creator.display_name if first.creator else None,
                inputs=first.inputs or {},
                generations=[generation_out(file, file.presentation.revision) for file in files],
            )
        )
    return GenerationHistory(items=items, total=total, page=page, page_size=page_size)


# --- Generating -------------------------------------------------------------------------


SectionSongs = dict[str, list[Song | None]]


def _songs(db: Session, values: WeeklyInput) -> SectionSongs:
    """The songs of each section in the order sung; None for an empty place or a deleted song."""
    ids = {section: values.song_ids(section) for section in SONG_SECTIONS}
    wanted = {song_id for section_ids in ids.values() for song_id in section_ids if song_id is not None}
    found = {
        song.id: song
        for song in db.scalars(
            select(Song).where(Song.id.in_(wanted)).options(undefer(Song.lyrics), undefer(Song.presentation_sequence))
        )
    }
    return {
        section: [found.get(song_id) if song_id is not None else None for song_id in section_ids]
        for section, section_ids in ids.items()
    }


def song_field(section: str, position: int) -> str:
    """The field of a song in the form and in error messages: "hiepLe", then "hiepLe.1", "hiepLe.2"."""
    field = SONG_FIELDS[section]
    return field if position == 0 else f"{field}.{position}"


def _block_ids(song: Song) -> set[str]:
    lyrics = song.lyrics or {}
    ids = {verse["id"] for verse in lyrics.get("verses") or []}
    if lyrics.get("chorus"):
        ids.add(lyrics["chorus"]["id"])
    return ids


def own_order(values: WeeklyInput, section: str, position: int, song: Song) -> list[str] | None:
    """The order chosen this week for the song at this place, without verses the song no longer
    has; None when it is the song's own order (or the song has no lyrics to order)."""
    chosen = values.sequence(section, position)
    if chosen is None or not song.lyrics:
        return None
    blocks = _block_ids(song)
    chosen = [block_id for block_id in chosen if block_id in blocks]
    return None if chosen == (song.presentation_sequence or []) else chosen


def weekly_content(values: WeeklyInput, songs: SectionSongs, errors: dict[str, str] | None = None) -> WeeklyContent:
    """The content of the decks, or AppError(422) naming every field still to complete (with
    `errors` already found in the rest of the request). Each song follows the order chosen for it
    this week, or its own."""
    errors = dict(errors or {})
    contents: dict[str, tuple[SongContent, ...]] = {}
    for section in SONG_SECTIONS:
        chosen = songs[section] or [None]
        section_contents: list[SongContent] = []
        for position, song in enumerate(chosen):
            field = song_field(section, position)
            if song is None:
                errors[field] = "errors.songRequired"
                continue
            order = own_order(values, section, position, song)
            slides = resolve_slides(song.lyrics or {}, song.presentation_sequence or [] if order is None else order)
            if not slides:
                errors[field] = "errors.songHasNoLyrics" if order is None else "errors.sequenceEmpty"
                continue
            if len(slides) > MAX_TOTAL_SLIDES:
                errors[field] = "errors.tooManyPresentationSlides"
                continue
            section_contents.append(SongContent(section, song.id, song.title, song.location, tuple(slides)))
        contents[section] = tuple(section_contents)
    if not values.dap_ca_text:
        errors["dapCaText"] = "errors.required"
    if not values.alleluia_text:
        errors["alleluiaText"] = "errors.required"
    if errors:
        raise AppError(422, "errors.presentationIncomplete", field_errors=errors)
    return WeeklyContent(contents, values.dap_ca_title or "", values.dap_ca_text, values.alleluia_text)


MoreSongs = list[tuple[str, int, int]]


def _week_columns(values: WeeklyInput, songs: SectionSongs) -> tuple[dict[str, Any], MoreSongs]:
    """The week's columns (the first song of each section, Đáp ca and Alleluia) and (section,
    position, song id) of the songs after the first one. Only songs found count: a draft keeps
    the songs chosen, in order, without the empty places."""
    chosen = {section: [song.id for song in songs[section] if song is not None] for section in SONG_SECTIONS}
    sequences: dict[str, dict[str, list[str]]] = {}
    for section in SONG_SECTIONS:
        for position, song in enumerate(songs[section]):
            order = own_order(values, section, position, song) if song is not None else None
            if song is not None and order is not None:
                sequences.setdefault(section, {})[str(song.id)] = order
    columns = {
        **{f"{section}_song_id": next(iter(chosen[section]), None) for section in SONG_SECTIONS},
        "dap_ca_title": values.dap_ca_title or "",
        "dap_ca_text": values.dap_ca_text,
        "alleluia_text": values.alleluia_text,
        "song_sequences": sequences or None,
    }
    more = sorted(
        (section, position, song_id)
        for section in SONG_SECTIONS
        for position, song_id in enumerate(chosen[section])
        if position > 0
    )
    return columns, more


def _deck_columns(body: GenerateInput, cover: PresentationImage | None) -> dict[str, Any]:
    """The deck kept with the week: the one just made, or the one set up in a draft, with the week
    of the liturgical year it is for."""
    return {
        "presentation_type": body.presentation_type,
        "file_name": body.file_name,
        "cover_image_id": cover.id if cover else None,
        "week_number": body.week_number,
        "liturgical_year": body.liturgical_year,
        "season": body.season,
    }


def _week(body: GenerateInput) -> LiturgicalWeek:
    return LiturgicalWeek(body.week_number, body.liturgical_year, body.season)


def _cover(db: Session, image_id: int | None, errors: dict[str, str]) -> PresentationImage | None:
    """The picture chosen for the first slide; a picture removed meanwhile is a field error."""
    if image_id is None:
        return None
    cover = db.get(PresentationImage, image_id)
    if cover is None:
        errors["coverImageId"] = "errors.coverImageGone"
    return cover


def _save_week(
    db: Session,
    actor: User,
    presentation_id: int | None,
    columns: dict[str, Any],
    more: MoreSongs,
    deck: dict[str, Any],
) -> tuple[WeeklyPresentation, bool]:
    """Creates or updates the week. Returns it and whether its input changed: a new week, or a new
    revision (files made before are outdated). Other deck settings are no new revision."""

    def rows() -> list[WeeklyPresentationSong]:
        return [
            WeeklyPresentationSong(section=section, position=position, song_id=song_id)
            for section, position, song_id in more
        ]

    if presentation_id is None:
        presentation = WeeklyPresentation(
            **columns, **deck, more_songs=rows(), created_by=actor.id, updated_by=actor.id
        )
        db.add(presentation)
        db.flush()
        return presentation, True
    statement = select(WeeklyPresentation).where(WeeklyPresentation.id == presentation_id)
    if db.get_bind().dialect.name == "postgresql":
        statement = statement.with_for_update()
    presentation = db.scalar(statement)
    if presentation is None:
        raise not_found()
    saved_more = sorted((row.section, row.position, row.song_id) for row in presentation.more_songs)
    input_changed = saved_more != more or any(getattr(presentation, name) != value for name, value in columns.items())
    deck_changed = any(getattr(presentation, name) != value for name, value in deck.items())
    if input_changed:
        for name, value in columns.items():
            setattr(presentation, name, value)
        if saved_more != more:
            # Old rows go first: the new ones reuse their (section, position).
            presentation.more_songs.clear()
            db.flush()
            presentation.more_songs.extend(rows())
        presentation.revision += 1
    if deck_changed:
        for name, value in deck.items():
            setattr(presentation, name, value)
    if input_changed or deck_changed:
        presentation.updated_at = utcnow()
        presentation.updated_by = actor.id
        db.flush()
    return presentation, input_changed


def _snapshot(values: WeeklyInput, songs: SectionSongs) -> dict[str, Any]:
    def song_entry(section: str, position: int, song: Song) -> dict[str, Any]:
        entry: dict[str, Any] = {"id": song.id, "title": song.title, "location": song.location}
        order = own_order(values, section, position, song)
        if order is not None:
            entry["sequence"] = order
        return entry

    return {
        "songs": {
            SONG_FIELDS[section]: [
                song_entry(section, position, song) for position, song in enumerate(section_songs) if song is not None
            ]
            for section, section_songs in songs.items()
        },
        "dapCaTitle": values.dap_ca_title or "",
        "dapCaText": values.dap_ca_text,
        "alleluiaText": values.alleluia_text,
        **({"week": _week(values).code()} if isinstance(values, GenerateInput) and _week(values).code() else {}),
    }


def _titles(songs: SectionSongs) -> str:
    return " · ".join(song.title for section in SONG_SECTIONS for song in songs.get(section, []) if song is not None)


def _deck_name(body: GenerateInput, day_name: str) -> str:
    """The name typed in the form, or the usual one: the day and the week ("Thứ Năm 1B MV")."""
    return f"{body.file_name or deck_name(day_name, _week(body))}.pptx"


def generate(db: Session, storage: Storage, settings: Settings, actor: User, body: GenerateInput) -> WeeklyPresentation:
    """Saves the week's input and builds the deck asked for (Thứ 5 or CN)."""
    errors: dict[str, str] = {}
    cover = _cover(db, body.cover_image_id, errors)
    songs = _songs(db, body)
    content = replace(weekly_content(body, songs, errors), week=_week(body))
    columns, more = _week_columns(body, songs)
    presentation, _ = _save_week(db, actor, body.presentation_id, columns, more, _deck_columns(body, cover))
    template = get_template(body.presentation_type)
    file_name = _deck_name(body, template.day_name)
    generation = PresentationGeneration(
        presentation_id=presentation.id,
        batch=secrets.token_hex(16),
        presentation_type=template.id,
        template_version=template.version,
        revision=presentation.revision,
        status="failed",
        file_name=file_name,
        warnings=[],
        inputs=_snapshot(body, songs),
        cover_image_id=cover.id if cover else None,
        created_by=actor.id,
    )
    stored: str | None = None
    try:
        cover_data = storage.read(cover.storage_key) if cover else None
        rendered = render_presentation(
            content,
            template,
            partial(asset_path, settings),
            cover_image=cover_data,
            title=Path(file_name).stem,
        )
    except Exception:
        logger.exception("Generating %s for weekly presentation %s failed", template.id, presentation.id)
        generation.error_message = "errors.generationFailed"
    else:
        key = new_presentation_key()
        try:
            storage.save(key, io.BytesIO(rendered.data), PPTX_MIME_TYPE)
        except Exception:
            logger.exception("Storing %s for weekly presentation %s failed", template.id, presentation.id)
            generation.error_message = "errors.fileSaveFailed"
        else:
            stored = key
            generation.status = "succeeded"
            generation.storage_key = key
            generation.size_bytes = len(rendered.data)
            generation.slide_count = rendered.slide_count
            generation.warnings = rendered.warnings
    db.add(generation)

    audit.record(
        db,
        actor,
        "presentation.generated",
        "presentation",
        presentation.id,
        summary=_titles(songs),
        details={"files": [{"type": template.id, "status": generation.status, "fileName": file_name}]},
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        if stored:
            storage.delete([stored])
        raise
    return load_presentation(db, presentation.id)


# --- Drafts -----------------------------------------------------------------------------


def save_draft(db: Session, actor: User, body: DraftInput) -> WeeklyPresentation:
    """Saves the week as it is, complete or not, with the deck to make ("Lưu nháp"; the form also
    saves on its own when it is left or not used for a while). Nothing is built. A change of the
    input is a new revision, so the files made before are outdated."""
    errors: dict[str, str] = {}
    cover = _cover(db, body.cover_image_id, errors)
    if errors:
        raise AppError(422, "errors.coverImageGone", field_errors=errors)
    songs = _songs(db, body)
    columns, more = _week_columns(body, songs)
    presentation, input_changed = _save_week(db, actor, body.presentation_id, columns, more, _deck_columns(body, cover))
    if input_changed:
        audit.record(db, actor, "presentation.saved", "presentation", presentation.id, summary=_titles(songs))
    db.commit()
    return load_presentation(db, presentation.id)


def _has_current_file() -> Any:
    """Whether a file was made from the week's input as it is now (correlated with the week)."""
    return (
        select(PresentationGeneration.id)
        .where(
            PresentationGeneration.presentation_id == WeeklyPresentation.id,
            PresentationGeneration.revision == WeeklyPresentation.revision,
            PresentationGeneration.status == "succeeded",
        )
        .exists()
    )


def drafts(db: Session) -> PresentationDrafts:
    """Weeks whose input, as saved, has no PowerPoint file yet: new weeks saved as drafts and weeks
    changed since their files were made. Most recently saved first."""
    unfinished = ~_has_current_file()
    total = db.scalar(select(func.count()).select_from(WeeklyPresentation).where(unfinished)) or 0
    weeks = db.scalars(
        select(WeeklyPresentation)
        .where(unfinished)
        .order_by(WeeklyPresentation.updated_at.desc(), WeeklyPresentation.id.desc())
        .limit(MAX_DRAFTS_LISTED)
        .options(selectinload(WeeklyPresentation.updater), selectinload(WeeklyPresentation.more_songs))
    ).all()
    ids = [week.id for week in weeks]
    with_files = set(
        db.scalars(
            select(PresentationGeneration.presentation_id).where(
                PresentationGeneration.presentation_id.in_(ids), PresentationGeneration.status == "succeeded"
            )
        )
    )
    refs = _song_refs(
        db, (song_id for week in weeks for section in SONG_SECTIONS for song_id in week.song_ids(section))
    )
    return PresentationDrafts(
        items=[
            PresentationDraft(
                id=week.id,
                updated_at=week.updated_at,
                updated_by_name=week.updater.display_name if week.updater else None,
                presentation_type=week.presentation_type,  # type: ignore[arg-type]
                file_name=week.file_name,
                week_number=week.week_number,
                liturgical_year=week.liturgical_year,
                season=week.season,
                songs=[
                    refs[song_id].title
                    for section in SONG_SECTIONS
                    for song_id in week.song_ids(section)
                    if song_id in refs
                ],
                has_files=week.id in with_files,
            )
            for week in weeks
        ],
        total=total,
    )


# --- Pictures of the first slide --------------------------------------------------------


def upload_cover_image(
    db: Session, storage: Storage, actor: User, file_name: str, data: bytes, background: str
) -> PresentationImage:
    """Prepares and stores a picture for the first slide. It is kept once a deck or a draft uses it."""
    purge_stale_cover_images(db, storage)
    if len(data) > MAX_IMAGE_BYTES:
        raise AppError(
            413, "errors.fileTooLarge", params={"name": file_name, "size": format_megabytes(MAX_IMAGE_BYTES)}
        )
    try:
        prepared = prepare_cover_image(data, background)
    except CoverImageError:
        raise AppError(415, "errors.imageType", params={"name": file_name}) from None
    key = new_cover_image_key()
    try:
        storage.save(key, io.BytesIO(prepared.data), "image/jpeg")
    except Exception as error:
        logger.exception("Storing a cover picture failed")
        raise AppError(502, "errors.uploadImage", params={"name": file_name}) from error
    image = PresentationImage(
        storage_key=key,
        file_name=file_name,
        width=prepared.width,
        height=prepared.height,
        size_bytes=len(prepared.data),
        created_by=actor.id,
    )
    db.add(image)
    try:
        db.commit()
    except Exception:
        db.rollback()
        storage.delete([key])
        raise
    return image


def cover_image(db: Session, image_id: int) -> PresentationImage:
    image = db.get(PresentationImage, image_id)
    if image is None:
        raise not_found()
    return image


def _unused_images(
    db: Session, image_ids: Iterable[int] | None = None, older_than: datetime | None = None
) -> list[PresentationImage]:
    """Pictures no generated file and no week refers to (among `image_ids`, or uploaded before
    `older_than`)."""
    in_files = select(PresentationGeneration.cover_image_id).where(PresentationGeneration.cover_image_id.is_not(None))
    in_weeks = select(WeeklyPresentation.cover_image_id).where(WeeklyPresentation.cover_image_id.is_not(None))
    statement = select(PresentationImage).where(
        PresentationImage.id.not_in(in_files), PresentationImage.id.not_in(in_weeks)
    )
    if image_ids is not None:
        statement = statement.where(PresentationImage.id.in_(list(image_ids)))
    if older_than is not None:
        statement = statement.where(PresentationImage.created_at < older_than)
    return list(db.scalars(statement))


def purge_stale_cover_images(db: Session, storage: Storage) -> int:
    """Pictures uploaded a day ago or more and used by no deck and no draft (the form was left)."""
    stale = _unused_images(db, older_than=utcnow() - PENDING_UPLOAD_LIFETIME)
    if not stale:
        return 0
    keys = [image.storage_key for image in stale]
    for image in stale:
        db.delete(image)
    db.commit()
    storage.delete(keys)
    return len(keys)


# --- Downloads and deleting -------------------------------------------------------------


def generated_file(db: Session, presentation_id: int, generation_id: int) -> PresentationGeneration:
    generation = db.get(PresentationGeneration, generation_id)
    if (
        generation is None
        or generation.presentation_id != presentation_id
        or generation.status != "succeeded"
        or not generation.storage_key
    ):
        raise not_found()
    return generation


def delete_presentation(db: Session, storage: Storage, actor: User, presentation_id: int) -> None:
    presentation = load_presentation(db, presentation_id)
    keys = [generation.storage_key for generation in presentation.generations if generation.storage_key]
    songs: SectionSongs = {
        section: [db.get(Song, song_id) for song_id in presentation.song_ids(section)] for section in SONG_SECTIONS
    }
    audit.record(
        db,
        actor,
        "presentation.deleted",
        "presentation",
        presentation.id,
        summary=_titles(songs),
        details={"files": len(keys)},
    )
    images = {generation.cover_image_id for generation in presentation.generations if generation.cover_image_id}
    if presentation.cover_image_id:
        images.add(presentation.cover_image_id)
    db.delete(presentation)
    db.flush()
    # Pictures used only by this week and its files go with them.
    unused = _unused_images(db, images) if images else []
    keys += [image.storage_key for image in unused]
    for image in unused:
        db.delete(image)
    db.commit()
    storage.delete(keys)

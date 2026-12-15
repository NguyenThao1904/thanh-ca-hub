"""Weekly PowerPoint decks: the week's input, generation, history and downloads.

Generating loads the week's songs once, builds one WeeklyContent and renders it with each
requested template. Every template is rendered and stored on its own: if one fails, the other
is kept, and only the failed one needs to be generated again.
"""

from __future__ import annotations

import io
import logging
import secrets
import zipfile
from collections.abc import Iterable
from functools import partial
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, undefer

from .. import audit
from ..config import Settings
from ..errors import AppError, not_found
from ..files import PPTX_MIME_TYPE, new_presentation_key
from ..location import format_location
from ..models import (
    PRESENTATION_TYPES,
    Category,
    PresentationGeneration,
    Song,
    User,
    WeeklyPresentation,
    WeeklyPresentationSong,
    utcnow,
)
from ..presentation.content import SongContent, WeeklyContent, resolve_slides
from ..presentation.render import bundled_asset, render_presentation
from ..presentation.templates import get_template
from ..presentation.templates.base import SONG_SECTIONS
from ..schemas import (
    GenerateInput,
    GenerationBatch,
    GenerationHistory,
    GenerationOut,
    PresentationWarning,
    SongRef,
    WeeklyInput,
    WeeklyPresentationOut,
)
from ..storage import Storage

logger = logging.getLogger(__name__)

# Field names of the song slots in the API (and in error messages).
SONG_FIELDS = {"nhap_le": "nhapLe", "dang_le": "dangLe", "hiep_le": "hiepLe", "ket_le": "ketLe"}
ZIP_FILE_NAME = "THỨ NĂM + CN.zip"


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
        created_at=presentation.created_at,
        updated_at=presentation.updated_at,
        created_by_name=presentation.creator.display_name if presentation.creator else None,
        updated_by_name=presentation.updater.display_name if presentation.updater else None,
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


def weekly_content(values: WeeklyInput, songs: SectionSongs) -> WeeklyContent:
    """The content of both decks, or AppError(422) naming every field still to complete."""
    errors: dict[str, str] = {}
    contents: dict[str, tuple[SongContent, ...]] = {}
    for section in SONG_SECTIONS:
        chosen = songs[section] or [None]
        section_contents: list[SongContent] = []
        for position, song in enumerate(chosen):
            if song is None:
                errors[song_field(section, position)] = "errors.songRequired"
                continue
            slides = resolve_slides(song.lyrics or {}, song.presentation_sequence or [])
            if not slides:
                errors[song_field(section, position)] = "errors.songHasNoLyrics"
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


def _input_fields(content: WeeklyContent) -> dict[str, Any]:
    """The columns of a complete week: the first song of each section, Đáp ca and Alleluia."""
    return {
        **{f"{section}_song_id": content.songs[section][0].song_id for section in SONG_SECTIONS},
        "dap_ca_title": content.psalm_reference,
        "dap_ca_text": content.psalm_text,
        "alleluia_text": content.alleluia_text,
    }


def _more_songs(content: WeeklyContent) -> list[tuple[str, int, int]]:
    """(section, position, song id) of the songs after the first one of their section."""
    return [
        (section, position, song.song_id)
        for section in SONG_SECTIONS
        for position, song in enumerate(content.songs[section])
        if position > 0
    ]


def _save_input(db: Session, actor: User, presentation_id: int | None, content: WeeklyContent) -> WeeklyPresentation:
    fields = _input_fields(content)
    more = sorted(_more_songs(content))

    def rows() -> list[WeeklyPresentationSong]:
        return [
            WeeklyPresentationSong(section=section, position=position, song_id=song_id)
            for section, position, song_id in more
        ]

    if presentation_id is None:
        presentation = WeeklyPresentation(**fields, more_songs=rows(), created_by=actor.id, updated_by=actor.id)
        db.add(presentation)
        db.flush()
        return presentation
    statement = select(WeeklyPresentation).where(WeeklyPresentation.id == presentation_id)
    if db.get_bind().dialect.name == "postgresql":
        statement = statement.with_for_update()
    presentation = db.scalar(statement)
    if presentation is None:
        raise not_found()
    saved_more = sorted((row.section, row.position, row.song_id) for row in presentation.more_songs)
    fields_changed = any(getattr(presentation, name) != value for name, value in fields.items())
    if fields_changed or saved_more != more:
        for name, value in fields.items():
            setattr(presentation, name, value)
        if saved_more != more:
            # Old rows go first: the new ones reuse their (section, position).
            presentation.more_songs.clear()
            db.flush()
            presentation.more_songs.extend(rows())
        presentation.revision += 1
        presentation.updated_at = utcnow()
        presentation.updated_by = actor.id
        db.flush()
    return presentation


def _snapshot(values: WeeklyInput, songs: SectionSongs) -> dict[str, Any]:
    return {
        "songs": {
            SONG_FIELDS[section]: [
                {"id": song.id, "title": song.title, "location": song.location}
                for song in section_songs
                if song is not None
            ]
            for section, section_songs in songs.items()
        },
        "dapCaTitle": values.dap_ca_title or "",
        "dapCaText": values.dap_ca_text,
        "alleluiaText": values.alleluia_text,
    }


def _titles(songs: SectionSongs) -> str:
    return " · ".join(song.title for section in SONG_SECTIONS for song in songs.get(section, []) if song is not None)


def generate(db: Session, storage: Storage, settings: Settings, actor: User, body: GenerateInput) -> WeeklyPresentation:
    """Saves the week's input and generates the requested decks (THỨ NĂM first, then CN)."""
    songs = _songs(db, body)
    content = weekly_content(body, songs)
    presentation = _save_input(db, actor, body.presentation_id, content)
    snapshot = _snapshot(body, songs)
    batch = secrets.token_hex(16)
    find_asset = partial(asset_path, settings)
    stored: list[str] = []
    files: list[PresentationGeneration] = []

    for presentation_type in [kind for kind in PRESENTATION_TYPES if kind in body.types]:
        template = get_template(presentation_type)  # type: ignore[arg-type]
        generation = PresentationGeneration(
            presentation_id=presentation.id,
            batch=batch,
            presentation_type=presentation_type,
            template_version=template.version,
            revision=presentation.revision,
            status="failed",
            file_name=template.file_name,
            warnings=[],
            inputs=snapshot,
            created_by=actor.id,
        )
        try:
            rendered = render_presentation(content, template, find_asset)
        except Exception:
            logger.exception("Generating %s for weekly presentation %s failed", presentation_type, presentation.id)
            generation.error_message = "errors.generationFailed"
        else:
            key = new_presentation_key()
            try:
                storage.save(key, io.BytesIO(rendered.data), PPTX_MIME_TYPE)
            except Exception:
                logger.exception("Storing %s for weekly presentation %s failed", presentation_type, presentation.id)
                generation.error_message = "errors.fileSaveFailed"
            else:
                stored.append(key)
                generation.status = "succeeded"
                generation.storage_key = key
                generation.size_bytes = len(rendered.data)
                generation.slide_count = rendered.slide_count
                generation.warnings = rendered.warnings
        db.add(generation)
        files.append(generation)

    audit.record(
        db,
        actor,
        "presentation.generated",
        "presentation",
        presentation.id,
        summary=_titles(songs),
        details={"files": [{"type": file.presentation_type, "status": file.status} for file in files]},
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        storage.delete(stored)
        raise
    return load_presentation(db, presentation.id)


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


def current_files(presentation: WeeklyPresentation) -> dict[str, PresentationGeneration]:
    """The newest generated file of each deck that matches the week's input as it is now."""
    files: dict[str, PresentationGeneration] = {}
    for generation in presentation.generations:  # newest first
        if (
            generation.status == "succeeded"
            and generation.revision == presentation.revision
            and generation.presentation_type not in files
        ):
            files[generation.presentation_type] = generation
    return files


def zip_both(db: Session, storage: Storage, presentation_id: int) -> bytes:
    """THỨ NĂM.pptx and CN.pptx of the current input in one ZIP ("Tải cả 2")."""
    files = current_files(load_presentation(db, presentation_id))
    if set(files) != set(PRESENTATION_TYPES):
        raise not_found()
    buffer = io.BytesIO()
    # .pptx files are already compressed.
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for presentation_type in PRESENTATION_TYPES:
            file = files[presentation_type]
            archive.writestr(file.file_name, storage.read(file.storage_key or ""))
    return buffer.getvalue()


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
    db.delete(presentation)
    db.commit()
    storage.delete(keys)

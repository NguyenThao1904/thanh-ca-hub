"""Copy the whole library (database rows and stored files) from one place to another.

Used to move from SQLite and a local folder to PostgreSQL and a bucket (for example to host
the app on Render with Neon and Cloudflare R2), and back: to keep a local copy of a hosted
library. `thanhca copy-data` runs it.

The target database must be new: its tables are created by the migrations and it must not
have users, songs, weekly decks or history yet. Ids are kept, and so is the next id of every
table, so links and history never point to the wrong song. Sessions are not copied: people
sign in again.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict
from sqlalchemy import Connection, Table, delete, func, insert, make_url, select, text

from ..config import Settings
from ..db import Database, alembic_config, run_migrations
from ..files import PPTX_MIME_TYPE
from ..models import AuditLog, Base, Song, User, WeeklyPresentation
from ..storage import create_storage

BATCH_ROWS = 500
SKIPPED_TABLES = {"sessions"}
# Content type of a stored file, from its extension (for tables without a mime_type column).
CONTENT_TYPES = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "pdf": "application/pdf",
    "pptx": PPTX_MIME_TYPE,
}


class TransferError(Exception):
    """The copy cannot be done; nothing has been copied."""


@dataclass
class TransferReport:
    rows: dict[str, int] = field(default_factory=dict)
    files: int = 0
    # Files the source database lists but its storage does not have.
    missing_files: list[str] = field(default_factory=list)


class _FileSettings(Settings):
    """Settings read from one file only: never from environment variables or backend/.env."""

    # utf-8-sig: Windows PowerShell 5.1 starts the files it writes with a byte order mark.
    model_config = SettingsConfigDict(env_file_encoding="utf-8-sig")

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return init_settings, dotenv_settings


def settings_from_file(path: Path) -> Settings:
    """The settings of another place (DATABASE_URL, STORAGE_BACKEND, S3_..., DATA_DIR) from a file."""
    if not path.is_file():
        raise TransferError(f"No settings file at {path}.")
    return _FileSettings(_env_file=path)


def describe(settings: Settings) -> str:
    """Where a library is, for messages (no password)."""
    url = make_url(settings.sqlalchemy_url)
    database = f"SQLite {url.database}" if settings.is_sqlite else f"PostgreSQL {url.host}/{url.database}"
    if settings.storage_backend == "s3":
        prefix = settings.s3_prefix.strip("/")
        files = f"bucket {settings.s3_bucket}" + (f"/{prefix}" if prefix else "")
    else:
        files = f"folder {settings.uploads_dir}"
    return f"{database}, files in {files}"


def copy_library(
    source: Settings, target: Settings, progress: Callable[[str], None] = lambda _message: None
) -> TransferReport:
    """Copies every row (except sessions) and every stored file from source to target."""
    if source.sqlalchemy_url == target.sqlalchemy_url:
        raise TransferError("The source and the target are the same database.")
    if source.is_sqlite:
        path = Path(make_url(source.sqlalchemy_url).database or "")
        if not path.is_file():
            raise TransferError(f"No database at {path}.")

    source_db, target_db = Database(source.sqlalchemy_url), Database(target.sqlalchemy_url)
    try:
        with source_db.engine.connect() as reader:
            if reader.dialect.name == "postgresql":
                # One consistent snapshot, even while people use the app.
                reader.execution_options(isolation_level="REPEATABLE READ")
            _check_revision(reader)

            run_migrations(target_db.engine)
            with target_db.engine.connect() as connection:
                _check_empty(connection)

            report = TransferReport()
            # Files first, so that no copied row points to a file the target does not have.
            files = _stored_files(reader)
            progress(f"Copying {len(files)} files...")
            source_files, target_files = create_storage(source), create_storage(target)
            for done, (key, content_type) in enumerate(files, start=1):
                try:
                    data = source_files.read(key)
                except Exception:
                    report.missing_files.append(key)
                    continue
                target_files.save(key, io.BytesIO(data), content_type)
                report.files += 1
                if done % 100 == 0:
                    progress(f"  {done} of {len(files)} files")

            progress("Copying the database...")
            tables = [table for table in Base.metadata.sorted_tables if table.name not in SKIPPED_TABLES]
            # One transaction: if anything fails, the target database stays as it was.
            with target_db.engine.begin() as writer:
                # A new database already has the default categories: replaced by the source's.
                for table in reversed(tables):
                    writer.execute(delete(table))
                for table in tables:
                    report.rows[table.name] = _copy_rows(reader, writer, table)
                for table in tables:
                    _carry_next_id(reader, writer, table)
            return report
    finally:
        source_db.dispose()
        target_db.dispose()


def _check_revision(connection: Connection) -> None:
    """The source must have the tables of this version of the app (same migrations)."""
    head = ScriptDirectory.from_config(alembic_config("")).get_current_head()
    current = MigrationContext.configure(connection).get_current_revision()
    if current is None:
        raise TransferError("The source database has no tables.")
    if current != head:
        raise TransferError(
            f"The source database is at version {current}, this version of the app expects {head}. "
            "Bring it up to date first (start its server once, or run `thanhca migrate` with its settings), "
            "or copy with the version of the app it runs."
        )


def _check_empty(connection: Connection) -> None:
    counts = {
        name: connection.scalar(select(func.count()).select_from(model)) or 0
        for name, model in (
            ("users", User),
            ("songs", Song),
            ("weekly decks", WeeklyPresentation),
            ("history entries", AuditLog),
        )
    }
    if any(counts.values()):
        found = ", ".join(f"{count} {name}" for name, count in counts.items() if count)
        raise TransferError(f"The target database already has data ({found}). Copy only into a new, empty database.")


def _stored_files(connection: Connection) -> list[tuple[str, str]]:
    """Every file the database refers to, with its content type: the storage_key of every table
    that has one (song files, generated decks, slide pictures, and any added later)."""
    files: list[tuple[str, str]] = []
    for table in Base.metadata.sorted_tables:
        key_column = table.c.get("storage_key")
        if key_column is None:
            continue
        type_column = table.c.get("mime_type")
        columns = [key_column] if type_column is None else [key_column, type_column]
        for row in connection.execute(select(*columns).where(key_column.is_not(None)).order_by(key_column)):
            key = row[0]
            if type_column is not None and row[1]:
                content_type = row[1]
            else:
                content_type = CONTENT_TYPES.get(key.rsplit(".", 1)[-1].lower(), "application/octet-stream")
            files.append((key, content_type))
    return files


def _copy_rows(reader: Connection, writer: Connection, table: Table) -> int:
    result = reader.execute(select(table).order_by(*table.primary_key.columns))
    copied = 0
    while rows := result.fetchmany(BATCH_ROWS):
        writer.execute(insert(table), [row._asdict() for row in rows])
        copied += len(rows)
    return copied


def _carry_next_id(reader: Connection, writer: Connection, table: Table) -> None:
    """New rows in the target get ids the source never gave, not even to deleted rows."""
    if table.autoincrement_column is None:
        return
    highest = max(_highest_id(reader, table), _highest_id(writer, table))
    if highest:
        _set_highest_id(writer, table, highest)


def _highest_id(connection: Connection, table: Table) -> int:
    """The highest id the table has given so far, deleted rows included."""
    column = table.autoincrement_column
    assert column is not None
    highest = connection.scalar(select(func.max(column))) or 0
    if connection.dialect.name == "sqlite":
        if connection.scalar(text("select 1 from sqlite_master where name = 'sqlite_sequence'")):
            used = connection.scalar(text("select seq from sqlite_sequence where name = :name"), {"name": table.name})
            highest = max(highest, used or 0)
    elif connection.dialect.name == "postgresql":
        sequence = connection.scalar(
            text("select pg_get_serial_sequence(:table, :column)"), {"table": table.name, "column": column.name}
        )
        if sequence:
            # The name comes from PostgreSQL itself (already quoted where needed).
            last_value, is_called = connection.execute(text(f"select last_value, is_called from {sequence}")).one()
            highest = max(highest, last_value if is_called else 0)
    return highest


def _set_highest_id(connection: Connection, table: Table, value: int) -> None:
    column = table.autoincrement_column
    assert column is not None
    if connection.dialect.name == "sqlite":
        values = {"name": table.name, "seq": value}
        updated = connection.execute(text("update sqlite_sequence set seq = :seq where name = :name"), values)
        if not updated.rowcount:
            connection.execute(text("insert into sqlite_sequence (name, seq) values (:name, :seq)"), values)
    elif connection.dialect.name == "postgresql":
        connection.execute(
            text("select setval(pg_get_serial_sequence(:table, :column), :value, true)"),
            {"table": table.name, "column": column.name, "value": value},
        )

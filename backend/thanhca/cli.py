"""Command line tasks: `thanhca migrate | create-admin | seed | import-catalog | cleanup | backup | copy-data`.

Run them from the backend folder with `uv run thanhca ...` (they use the same
settings as the server: environment variables or backend/.env).
"""

from __future__ import annotations

import argparse
import getpass
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from .config import Settings
from .db import Database, run_migrations
from .security import PASSWORD_MAX, PASSWORD_MIN
from .storage import create_storage


def _database(settings: Settings) -> Database:
    return Database(settings.sqlalchemy_url)


def migrate(settings: Settings, _args: argparse.Namespace) -> int:
    database = _database(settings)
    run_migrations(database.engine)
    print(f"Database is up to date ({database.engine.url.get_backend_name()}).")
    return 0


def create_admin(settings: Settings, args: argparse.Namespace) -> int:
    from pydantic_core import PydanticCustomError

    from .schemas import USERNAME_MAX, USERNAME_MIN, clean_username
    from .services.users import ensure_admin
    from .text import clean_line

    try:
        username = clean_username(args.username)
    except PydanticCustomError:
        print(
            f"Not a valid username: {args.username!r}. Use {USERNAME_MIN} to {USERNAME_MAX} letters (a-z), digits, "
            "dots, hyphens or underscores. Example: --username anna",
            file=sys.stderr,
        )
        return 1
    name = clean_line(args.name or "")[:100] or None

    password = args.password
    # Ask only in an interactive terminal (on Windows, input from NUL also claims to be one).
    if password is None and sys.stdin.isatty() and sys.stdout.isatty():
        password = getpass.getpass("Password (leave empty to keep an existing account's password): ") or None
    if password is not None and not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        print(f"The password must be {PASSWORD_MIN} to {PASSWORD_MAX} characters long.", file=sys.stderr)
        return 1

    database = _database(settings)
    run_migrations(database.engine)
    with database.session() as session:
        try:
            user, created = ensure_admin(session, username, password, name)
        except ValueError as error:
            print(error, file=sys.stderr)
            return 1
        action = "Created" if created else "Updated"
        print(f"{action} admin account {user.username} ({user.display_name}). You can now sign in.")
    return 0


def seed(settings: Settings, _args: argparse.Namespace) -> int:
    from .sample_data import load_sample_songs

    database = _database(settings)
    run_migrations(database.engine)
    with database.session() as session:
        added = load_sample_songs(session)
    print(f"Added {added} sample songs.")
    return 0


def import_catalog(settings: Settings, args: argparse.Namespace) -> int:
    from .services.catalog import CatalogError, read_catalog
    from .services.catalog import import_catalog as run_import

    source = Path(args.csv)
    if not source.is_file():
        print(f"No file at {source}.", file=sys.stderr)
        return 1
    try:
        rows = read_catalog(source.read_bytes())
    except CatalogError as error:
        print(f"{source.name}: {error}", file=sys.stderr)
        return 1
    folder = Path(args.lyrics_dir) if args.lyrics_dir else None
    if folder is not None and not folder.is_dir():
        print(f"No folder at {folder}.", file=sys.stderr)
        return 1

    database = _database(settings)
    run_migrations(database.engine)
    if args.replace:
        if settings.is_sqlite:
            # Everything is deleted first: keep a copy to go back to.
            if backup(settings, argparse.Namespace(output=None)) != 0:
                return 1
        else:
            print("PostgreSQL: make sure you have a backup (pg_dump) before replacing the library.")
    with database.session() as session:
        report = run_import(session, rows, lyrics_folder=folder, replace=args.replace)
    # The rows are gone; remove their files too.
    create_storage(settings).delete(report.removed_files)

    lines = report.lines()
    if args.report:
        target = Path(args.report).resolve()
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(line for line in lines if not line.startswith(" ")))
        print(f"Details: {target}")
    else:
        print("\n".join(lines))
    return 0


def cleanup(settings: Settings, _args: argparse.Namespace) -> int:
    from .services.presentations import purge_stale_cover_images
    from .services.songs import purge_stale_uploads
    from .services.users import purge_expired_sessions

    database = _database(settings)
    storage = create_storage(settings)
    with database.session() as session:
        sessions = purge_expired_sessions(session)
        uploads = purge_stale_uploads(session, storage)
        pictures = purge_stale_cover_images(session, storage)
    print(f"Removed {sessions} expired sessions, {uploads} unused uploads and {pictures} unused slide pictures.")
    return 0


def backup(settings: Settings, args: argparse.Namespace) -> int:
    """A zip with a consistent copy of the SQLite database and every uploaded file.

    Safe while the server is running. To restore: stop the server, and unzip the
    file into the data folder (thanhca.db and files/).
    """
    if not settings.is_sqlite:
        print(
            "The database is PostgreSQL: copy the library (database and files) into a local folder with\n"
            "`thanhca copy-data --from <its settings file>` (see README, Backups), or use your provider's backups.",
            file=sys.stderr,
        )
        return 1
    database = Path(settings.sqlalchemy_url.removeprefix("sqlite:///"))
    if not database.is_file():
        print(f"No database at {database}.", file=sys.stderr)
        return 1
    target = Path(args.output or f"thanhca-backup-{datetime.now():%Y-%m-%d-%H%M}.zip").resolve()

    files = 0
    with tempfile.TemporaryDirectory() as folder:
        snapshot = Path(folder) / "thanhca.db"
        source, copy = sqlite3.connect(database), sqlite3.connect(snapshot)
        try:
            # SQLite's online backup: a consistent copy even while people use the app.
            source.backup(copy)
        finally:
            source.close()
            copy.close()
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot, "thanhca.db")
            if settings.storage_backend == "local" and settings.uploads_dir.is_dir():
                for path in sorted(settings.uploads_dir.rglob("*")):
                    if path.is_file() and not path.name.startswith(".upload-"):
                        archive.write(path, (Path("files") / path.relative_to(settings.uploads_dir)).as_posix())
                        files += 1
    note = "" if settings.storage_backend == "local" else " (files are in the S3 bucket, not in this backup)"
    print(f"Backup written to {target}: database and {files} files{note}.")
    return 0


def copy_data(settings: Settings, args: argparse.Namespace) -> int:
    """Copies the database and files to the place a settings file describes (--to), or from it (--from).

    The other side is read from that file only (DATABASE_URL, STORAGE_BACKEND, S3_..., DATA_DIR);
    this side uses the usual settings. The target database must be new and empty.
    """
    from .services.transfer import TransferError, copy_library, describe, settings_from_file

    try:
        other = settings_from_file(Path(args.to or args.from_))
    except TransferError as error:
        print(error, file=sys.stderr)
        return 1
    source, target = (settings, other) if args.to else (other, settings)
    print(f"From: {describe(source)}")
    print(f"To:   {describe(target)}")
    try:
        report = copy_library(source, target, progress=print)
    except TransferError as error:
        print(error, file=sys.stderr)
        return 1

    rows = report.rows
    print(
        f"Copied {rows.get('songs', 0)} songs, {rows.get('categories', 0)} categories, {rows.get('users', 0)} users, "
        f"{rows.get('weekly_presentations', 0)} weekly decks, {rows.get('audit_logs', 0)} history entries "
        f"and {report.files} files. People sign in again with their usual password."
    )
    if report.missing_files:
        print(
            f"{len(report.missing_files)} files listed in the database were missing and not copied: "
            + ", ".join(report.missing_files[:10])
            + (" ..." if len(report.missing_files) > 10 else ""),
            file=sys.stderr,
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="thanhca", description="Thánh Ca Hub maintenance tasks.")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("migrate", help="create or update the database tables").set_defaults(run=migrate)

    admin = commands.add_parser("create-admin", help="create an admin account (or promote an existing one)")
    admin.add_argument("--username", required=True, help="used to sign in, e.g. 'anna'")
    admin.add_argument("--password", help="at least 8 characters; asked for if omitted")
    admin.add_argument("--name", help="display name, e.g. 'Anna Nguyễn'")
    admin.set_defaults(run=create_admin)

    commands.add_parser("seed", help="add 36 fictional sample songs (to try the app)").set_defaults(run=seed)
    catalog = commands.add_parser(
        "import-catalog",
        help="add the songs of the catalogue spreadsheet (CSV UTF-8) and the lyrics of matching PowerPoint files",
    )
    catalog.add_argument("csv", help="the catalogue saved as 'CSV UTF-8' (Tên bài, Thư mục.Trang, Tác giả, ...)")
    catalog.add_argument("--lyrics-dir", help="folder of one-song .pptx files, named after the songs' titles")
    catalog.add_argument(
        "--replace",
        action="store_true",
        help="first delete every song, weekly deck and history entry (SQLite: a backup is made first)",
    )
    catalog.add_argument("--report", help="write the full report (skipped rows, lyrics to check) to this file")
    catalog.set_defaults(run=import_catalog)

    commands.add_parser("cleanup", help="remove expired sessions and unused uploads").set_defaults(run=cleanup)

    save = commands.add_parser("backup", help="zip the SQLite database and uploaded files")
    save.add_argument("--output", help="zip file to write (default: thanhca-backup-<date>.zip)")
    save.set_defaults(run=backup)

    copy = commands.add_parser(
        "copy-data",
        help="copy the database and files to another place (e.g. PostgreSQL and a bucket), or from it",
    )
    direction = copy.add_mutually_exclusive_group(required=True)
    direction.add_argument(
        "--to", metavar="SETTINGS_FILE", help="settings file of the place to copy to; its database must be empty"
    )
    direction.add_argument(
        "--from",
        dest="from_",
        metavar="SETTINGS_FILE",
        help="settings file of the place to copy from; this side's database must be empty",
    )
    copy.set_defaults(run=copy_data)

    args = parser.parse_args(argv)
    # Vietnamese names print correctly even when the console is not UTF-8.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    return args.run(Settings(), args)


if __name__ == "__main__":
    sys.exit(main())

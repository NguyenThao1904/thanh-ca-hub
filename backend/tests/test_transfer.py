"""Copying the library to another database and file storage, and back (`thanhca copy-data`)."""

from __future__ import annotations

import argparse
import io
from pathlib import Path

import boto3
import pytest
from moto import mock_aws
from sqlalchemy import func, select, text

from thanhca import cli
from thanhca.config import Settings
from thanhca.db import Database, run_migrations
from thanhca.files import PPTX_MIME_TYPE
from thanhca.models import (
    Attachment,
    Category,
    PresentationGeneration,
    Song,
    User,
    UserSession,
    WeeklyPresentation,
)
from thanhca.services.transfer import TransferError, copy_library, settings_from_file
from thanhca.storage import create_storage

from helpers import song_id

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PDF = b"%PDF-1.7\n" + b"0" * 500
DECK = "presentations/" + "d" * 32 + ".pptx"


def local_place(folder: Path) -> Settings:
    return Settings(
        _env_file=None,
        data_dir=folder,
        auto_migrate=False,
        storage_backend="local",
        frontend_dist=folder / "no-web-app",
    )


def bucket_place(folder: Path) -> Settings:
    return local_place(folder).model_copy(
        update={
            "storage_backend": "s3",
            "s3_bucket": "choir-files",
            "s3_region": "us-east-1",
            "s3_access_key_id": "test",
            "s3_secret_access_key": "test",
            "s3_prefix": "thanhca",
        }
    )


def add_files_and_a_deck(app, admin) -> int:
    """Song 125 gets a scanned page and a PDF, and a weekly deck file is generated: returns the song id."""
    song = song_id(app, 125)
    uploads = []
    for content, name, file_type in ((JPEG, "trang 1.jpg", "image"), (PDF, "Bài hát.pdf", "pdf")):
        response = admin.post(
            "/api/uploads", data={"fileType": file_type}, files={"file": (name, content, "application/octet-stream")}
        )
        assert response.status_code == 201, response.text
        uploads.append(response.json()["id"])
    response = admin.put(
        f"/api/songs/{song}/files", json={"images": [{"uploadId": uploads[0]}], "pdf": {"uploadId": uploads[1]}}
    )
    assert response.status_code == 200, response.text

    with app.state.db.session() as session:
        week = WeeklyPresentation(nhap_le_song_id=song)
        session.add(week)
        session.flush()
        session.add(
            PresentationGeneration(
                presentation_id=week.id,
                batch="b" * 32,
                presentation_type="CN",
                template_version="test",
                revision=1,
                status="succeeded",
                file_name="CN.pptx",
                storage_key=DECK,
                size_bytes=4,
                slide_count=1,
            )
        )
        session.commit()
    app.state.storage.save(DECK, io.BytesIO(b"deck"), PPTX_MIME_TYPE)
    return song


def test_copy_keeps_ids_files_and_the_next_id(app, settings, admin, sample_songs, tmp_path):
    song = add_files_and_a_deck(app, admin)
    with app.state.db.session() as session:
        # A deleted song: the copy must never give its id to a new song.
        last = session.scalar(select(Song).order_by(Song.id.desc()))
        deleted_id = last.id
        session.delete(last)
        session.commit()
        songs = session.scalars(select(Song.id).order_by(Song.id)).all()
        users = session.scalars(select(User.username).order_by(User.id)).all()
        files = session.scalars(select(Attachment.storage_key).order_by(Attachment.id)).all()

    target = local_place(tmp_path / "copy")
    report = copy_library(settings, target)

    assert report.rows["songs"] == len(songs) == sample_songs - 1
    assert report.rows["presentation_generations"] == 1
    assert report.files == 3 and not report.missing_files
    assert "sessions" not in report.rows

    copy = Database(target.sqlalchemy_url)
    with copy.session() as session:
        assert session.scalars(select(Song.id).order_by(Song.id)).all() == songs
        assert session.scalars(select(User.username).order_by(User.id)).all() == users
        assert [file.storage_key for file in session.get(Song, song).attachments] == files
        # People sign in again on the copy.
        assert session.scalar(select(func.count()).select_from(UserSession)) == 0

        category = session.scalars(select(Category).order_by(Category.id)).first()
        new = Song(category_id=category.id, binder_number=1, page_number=999, title="Bài mới")
        session.add(new)
        session.commit()
        assert new.id == deleted_id + 1
    copy.dispose()

    copied_files = create_storage(target)
    for key in [*files, DECK]:
        assert copied_files.read(key) == app.state.storage.read(key)


@mock_aws
def test_copy_to_a_bucket_and_back(app, settings, admin, sample_songs, tmp_path):
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket="choir-files")
    add_files_and_a_deck(app, admin)

    hosted = bucket_place(tmp_path / "hosted")
    assert copy_library(settings, hosted).files == 3
    keys = [item["Key"] for item in s3.list_objects_v2(Bucket="choir-files")["Contents"]]
    assert len(keys) == 3 and all(key.startswith("thanhca/") for key in keys)
    # Content types come from the rows, or from the extension where a table has none.
    assert s3.head_object(Bucket="choir-files", Key="thanhca/" + DECK)["ContentType"] == PPTX_MIME_TYPE

    back = local_place(tmp_path / "back")
    report = copy_library(hosted, back)
    assert report.files == 3 and report.rows["songs"] == sample_songs
    with app.state.db.session() as session:
        titles = session.scalars(select(Song.title).order_by(Song.id)).all()
    copy = Database(back.sqlalchemy_url)
    with copy.session() as session:
        assert session.scalars(select(Song.title).order_by(Song.id)).all() == titles
    copy.dispose()
    assert create_storage(back).read(DECK) == b"deck"


def test_copy_refuses_unsafe_sources_and_targets(app, settings, sample_songs, tmp_path):
    with pytest.raises(TransferError, match="same database"):
        copy_library(settings, settings)
    with pytest.raises(TransferError, match="No database"):
        copy_library(local_place(tmp_path / "nothing"), local_place(tmp_path / "target"))

    used = local_place(tmp_path / "used")
    copy_library(settings, used)
    with pytest.raises(TransferError, match="already has data"):
        copy_library(settings, used)

    # A source with the tables of another version of the app.
    old = local_place(tmp_path / "old")
    database = Database(old.sqlalchemy_url)
    run_migrations(database.engine)
    with database.engine.begin() as connection:
        connection.execute(text("update alembic_version set version_num = '0001'"))
    database.dispose()
    with pytest.raises(TransferError, match="version 0001"):
        copy_library(old, local_place(tmp_path / "new"))


def test_the_other_place_is_read_from_its_file_only(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://not-this@db.example.org/other")
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    path = tmp_path / ".env.render"
    # Windows PowerShell 5.1 writes files with a byte order mark.
    path.write_text(f"DATA_DIR={(tmp_path / 'there').as_posix()}\nS3_BUCKET=choir\n", encoding="utf-8-sig")

    other = settings_from_file(path)
    assert other.is_sqlite and other.data_dir == tmp_path / "there"
    assert other.storage_backend == "local" and other.s3_bucket == "choir"
    with pytest.raises(TransferError, match="No settings file"):
        settings_from_file(tmp_path / "missing.env")


def test_copy_data_command_both_ways(app, settings, sample_songs, tmp_path, capsys):
    path = tmp_path / ".env.copy"
    path.write_text(f"DATA_DIR={(tmp_path / 'copy').as_posix()}\n", encoding="utf-8")

    assert cli.copy_data(settings, argparse.Namespace(to=str(path), from_=None)) == 0
    output = capsys.readouterr().out
    assert "To:   SQLite" in output and f"Copied {sample_songs} songs" in output

    # From that place into another new one; a second time is refused (not empty any more).
    again = local_place(tmp_path / "again")
    assert cli.copy_data(again, argparse.Namespace(to=None, from_=str(path))) == 0
    assert cli.copy_data(again, argparse.Namespace(to=None, from_=str(path))) == 1
    assert "already has data" in capsys.readouterr().err

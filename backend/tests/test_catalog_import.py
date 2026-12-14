"""`thanhca import-catalog`: the catalogue spreadsheet (CSV) and the lyrics of matching PowerPoint files."""

from __future__ import annotations

import argparse
import io
from pathlib import Path

import pytest
from pptx import Presentation
from pptx.util import Inches, Pt
from sqlalchemy import func, select

from thanhca import cli
from thanhca.models import AuditLog, Category, Song, User, WeeklyPresentation
from thanhca.services.catalog import (
    CREDITED,
    NO_MATCH,
    UNCREDITED,
    WHOLE_NAME,
    WITHOUT_NUMBER,
    CatalogError,
    LyricsFile,
    compact,
    credit_matches,
    import_catalog,
    match_file,
    read_catalog,
    title_key,
)

HEADER = "STT,Tên bài,Câu đầu,Dùng trong lễ,Thư mục,Thư mục.Trang,Tác giả,Hình ảnh,Ghi chú,,\n"


def catalog(*lines: str) -> bytes:
    """A catalogue as Excel saves it ("CSV UTF-8": with a byte order mark)."""
    return ("﻿" + HEADER + "".join(f"{line}\n" for line in lines)).encode("utf-8")


def deck(*slides: str) -> bytes:
    prs = Presentation()
    for text in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        box = slide.shapes.add_textbox(Inches(0.2), Inches(1), Inches(9), Inches(5))
        for index, line in enumerate(text.split("\n")):
            paragraph = box.text_frame.paragraphs[0] if index == 0 else box.text_frame.add_paragraph()
            run = paragraph.add_run()
            run.text = line
            run.font.size = Pt(40)
    buffer = io.BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


def songs_by_location(db) -> dict[str, Song]:
    return {song.location: song for song in db.scalars(select(Song))}


def run(db, *lines: str, **options):
    return import_catalog(db, read_catalog(catalog(*lines)), **options)


# --- The spreadsheet ------------------------------------------------------------------------


def test_rows_of_one_song_are_merged(db):
    report = run(
        db,
        "1,TV.89,,CN THƯỜNG NIÊN 29 B,Đáp ca,ĐC-1.11,Hải Triều,,1 mặt",
        "2,TV.89,,CN THƯỜNG NIÊN 23 C,Đáp ca,ĐC-1.11,,,",
        "3,TV.89,,cn thường niên 29 b,Đáp ca,ĐC-1.11,Hải Triều,,1 mặt",
        "4,Biến đổi đời con,Biến đổi đời con Chúa ơi...,,Ca nguyện,CN-1.02,,,",
        # The export repeats whole sections.
        "5,Biến đổi đời con,Biến đổi đời con Chúa ơi...,,Ca nguyện,CN-1.02,,,",
    )
    assert (report.rows, len(report.added), report.skipped) == (5, 2, [])
    songs = songs_by_location(db)
    assert set(songs) == {"ĐC-1.11", "CN-1.02"}
    psalm = songs["ĐC-1.11"]
    assert (psalm.title, psalm.composer, psalm.song_number) == ("TV.89", "Hải Triều", None)
    assert psalm.notes == "Dùng trong lễ: CN THƯỜNG NIÊN 29 B; CN THƯỜNG NIÊN 23 C\n1 mặt"
    assert songs["CN-1.02"].first_sentence == "Biến đổi đời con Chúa ơi..."
    assert songs["CN-1.02"].notes is None
    # Searchable like a song typed in the form.
    assert songs["CN-1.02"].title_key == "bien doi doi con"


def test_problem_rows_are_skipped_and_reported(db):
    report = run(
        db,
        "1,Cầu cho cha mẹ 9,,,Dân tộc,DT.1,,,",
        "2,MẪU ALLELUIA,,,Đáp ca,ĐC-2.,Lm.Xuân Thảo,,",
        "3,Bài lạ,,,Khác,XX-1.01,,,",
        "4,Niềm vui thiết tha,,,Nhập lễ,NL-1.04,,,",
        "5,Tình Ngài yêu,,,Nhập lễ,NL-1.04,,,",
        # The back of sheet 29 is the same location.
        "6,TV.53,,,Đáp ca,ĐC-1.29,Thái Nguyên,,",
        "7,TV.117,,,Đáp ca,ĐC-1.29B,Thái Nguyên,,",
        "8,,,,Nhập lễ,NL-1.09,,,",
        "9,Tiến tới,,,Nhập lễ,NL-1.01,,,",
        "10,Trang quá lớn,,,Nhập lễ,NL-1.1000,,,",
    )
    assert set(songs_by_location(db)) == {"NL-1.01"}
    reasons = {(item.location, item.reason.split(" (")[0]): item for item in report.skipped}
    assert set(reasons) == {
        ("DT.1", "location is not in the form CODE-BINDER.PAGE"),
        ("ĐC-2.", "location is not in the form CODE-BINDER.PAGE"),
        ("XX-1.01", "no category with the code XX"),
        ("NL-1.04", "different songs at one location"),
        ("ĐC-1.29", "different songs at one location"),
        ("NL-1.09", "no title"),
        ("NL-1.1000", "binder must be 1-50 and page 1-999"),
    }
    back = reasons[("ĐC-1.29", "different songs at one location")]
    assert (back.titles, back.written_locations, [row.row for row in back.rows]) == (
        ["TV.53", "TV.117"],
        ["ĐC-1.29", "ĐC-1.29B"],
        [7, 8],
    )
    lines = report.lines()
    assert "Not imported (8 songs; fix the spreadsheet and run the import again):" in lines
    assert "  NL-1.04 · Niềm vui thiết tha | Tình Ngài yêu" in lines


def test_binders_are_added_when_the_catalogue_uses_more(db):
    report = run(db, "1,Mẹ ơi,,,Đức Mẹ,MA-3.01,,,", "2,Kết lễ,,,Kết lễ,KL-1.02,,,")
    assert report.binders == [("MA", 2, 3)]
    assert db.scalar(select(Category.binder_count).where(Category.code == "MA")) == 3
    assert db.scalar(select(Category.binder_count).where(Category.code == "KL")) == 1


def test_replace_deletes_songs_weekly_decks_and_history_but_not_users(db, admin, sample_songs):
    db.add(WeeklyPresentation())
    db.add(AuditLog(action="song.created", entity_type="song"))
    db.commit()
    history = db.scalar(select(func.count()).select_from(AuditLog))

    report = run(db, "1,Tiến tới,,,Nhập lễ,NL-1.01,,,", replace=True)

    assert report.removed == {
        "songs": sample_songs,
        "song files": 0,
        "weekly inputs": 1,
        "generated decks": 0,
        "history entries": history,
    }
    assert [song.title for song in db.scalars(select(Song))] == ["Tiến tới"]
    assert db.scalar(select(func.count()).select_from(WeeklyPresentation)) == 0
    assert db.scalar(select(func.count()).select_from(AuditLog)) == 0
    assert db.scalar(select(func.count()).select_from(User)) == 1
    assert db.scalar(select(func.count()).select_from(Category)) == 14


def test_without_replace_taken_locations_are_kept(db, sample_songs):
    report = run(db, "1,Tiến tới,,,Nhập lễ,NL-1.01,,,", "2,Lên đền thánh,,,Nhập lễ,NL-1.20,,,")
    assert [song.title for song in report.added] == ["Lên đền thánh"]
    assert report.skipped[0].reason == "location already holds the song 'Con Hân Hoan Tiến Vào'"
    assert songs_by_location(db)["NL-1.01"].title == "Con Hân Hoan Tiến Vào"


def test_unusable_files_are_refused():
    with pytest.raises(CatalogError, match="UTF-8"):
        read_catalog("Tên bài,Thư mục.Trang\nBài,NL-1.01\n".encode("cp1258", errors="replace"))
    with pytest.raises(CatalogError, match="Missing column"):
        read_catalog("STT,Tên bài\n1,Bài\n".encode())
    with pytest.raises(CatalogError, match="empty"):
        read_catalog(b"")


# --- Matching file names to songs -----------------------------------------------------------


def test_title_keys_ignore_spelling_variants():
    assert title_key("Niềm hy vọng") == title_key("niem hi vong") == "niem hi vong"
    assert title_key("Chớ ganh tỵ") == title_key("Cho ganh ti")
    assert title_key("Hãy tha thứ") != title_key("Hai tha thu")
    assert compact(title_key("Can vê chiều buồn")) == compact(title_key("Canve chieu buon"))


@pytest.mark.parametrize(
    ("credit", "composer", "expected"),
    [
        ("minh tam", "Minh Tâm", True),
        ("dch", "Đinh Công Huỳnh", True),
        ("pqh", "JB.Phạm Quốc Huân", True),
        ("lm nguyen duy", "Lm.Nguyễn Duy", True),
        ("nhc vx", "Viễn Xứ", True),
        ("hong tran pham dinh tai", "Phạm Đình Tài", True),
        ("tu duyen", "Minh Tâm", False),
        ("full", "Minh Tâm", False),
        ("minh tam", None, False),
    ],
)
def test_credits_in_file_names(credit, composer, expected):
    assert credit_matches(credit, composer) is expected


def index(*songs: Song) -> dict[str, list[Song]]:
    by_title: dict[str, list[Song]] = {}
    for song in songs:
        by_title.setdefault(compact(title_key(song.title)), []).append(song)
    return by_title


def test_file_names_match_titles_and_composers():
    minh_tam = Song(title="Bài ca bác ái", composer="Minh Tâm")
    nuoc_troi = Song(title="Nước Trời")
    phanxico = Song(title="Nước trời", composer="Phanxico")
    duy = Song(title="Nguyện dâng lên Chúa", composer="Lm.Nguyễn Duy")
    huan = Song(title="Nguyện dâng lên Chúa", composer="JB.Phạm Quốc Huân")
    be_nho = Song(title="Tâm tình bé nhỏ")
    by_title = index(minh_tam, nuoc_troi, phanxico, duy, huan, be_nho)

    def match(name: str):
        return match_file(LyricsFile.from_path(Path(name)), by_title)

    assert match("bai ca bac ai.pptx") == ([minh_tam], WHOLE_NAME)
    assert match("Bai ca bac ai - Minh Tam.pptx") == ([minh_tam], CREDITED)
    # Another composer's setting of the same title is not this song.
    assert match("bai ca bac ai - tu duyen.pptx") == ([], NO_MATCH)
    assert match("nuoc troi - thai nguyen.pptx") == ([nuoc_troi], UNCREDITED)
    assert match("Nuoc Troi.pptx") == ([nuoc_troi, phanxico], WHOLE_NAME)
    assert match("nguyen dang len chua_pqh.pptx") == ([huan], CREDITED)
    assert match("nguyen dang len chua pqh.pptx") == ([huan], CREDITED)
    assert match("nguyen dang len chua 2.pptx") == ([duy, huan], WITHOUT_NUMBER)
    assert match("tam tinh be nho1 [Autosaved].pptx") == ([be_nho], WITHOUT_NUMBER)
    assert LyricsFile.from_path(Path("tam tinh be nho1 [Autosaved].pptx")).noisy
    assert match("chung con can den chua 16-9.pptx") == ([], NO_MATCH)


# --- Lyrics ---------------------------------------------------------------------------------


def test_lyrics_are_read_from_the_matching_files(db, tmp_path):
    files = {
        "Bai ca bac ai - Minh Tam.pptx": deck("1. Lời một của Minh Tâm", "ĐK: Điệp khúc Minh Tâm"),
        "bai ca bac ai - tu duyen.pptx": deck("1. Lời của Từ Duyên"),
        "Hay tha thu.pptx": deck("1. Ai bài nào"),
        # The chorus differs between its repeats: a warning.
        "Hat len 1.pptx": deck("ĐK: Một", "1. Bản cũ", "ĐK: Hai"),
        "Hat len 2.pptx": deck("1. Bản mới"),
        "Hai vi sao sang.ppt": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(512),
        "Khong co bai nay.pptx": deck("1. Không ai hát"),
        "ghi chu.txt": b"not a deck",
    }
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)

    report = run(
        db,
        "1,Bài ca bác ái,,,Ca nguyện,CN-4.12,Minh Tâm,,",
        "2,Hãy tha thứ,,,Ca nguyện,CN-1.15,Quốc Thái,,",
        "3,Hãy tha thứ,,,Ca nguyện,CN-1.16,Đinh Công Huỳnh,,",
        "4,Hát lên,,,Ca nguyện,CN-1.17,,,",
        "5,Hai vì sao sáng,,,Chư Thánh,CT-1.11,,,",
        "6,Bài không có file,,,Ca nguyện,CN-1.18,,,",
        lyrics_folder=tmp_path,
    )
    songs = songs_by_location(db)
    assert songs["CN-4.12"].lyrics == {
        "verses": [{"id": "verse_1", "label": "1", "slides": ["Lời một của Minh Tâm"]}],
        "chorus": {"id": "chorus", "label": "ĐK", "slides": ["Điệp khúc Minh Tâm"]},
    }
    assert songs["CN-4.12"].presentation_sequence == ["verse_1", "chorus"]
    # Fewer warnings wins between two numbered copies.
    assert songs["CN-1.17"].lyrics["verses"][0]["slides"] == ["Bản mới"]
    assert songs["CN-1.15"].lyrics is None and songs["CN-1.16"].lyrics is None
    assert songs["CT-1.11"].lyrics is None

    lyrics = report.lyrics
    assert [(item.song, item.file, item.alternatives) for item in lyrics.imported] == [
        ("CN-4.12 · Bài ca bác ái", "Bai ca bac ai - Minh Tam.pptx", []),
        ("CN-1.17 · Hát lên", "Hat len 2.pptx", ["Hat len 1.pptx"]),
    ]
    assert lyrics.failed == [
        (
            "CT-1.11 · Hai vì sao sáng",
            "Hai vi sao sang.ppt",
            "old .ppt format (or password): open it in PowerPoint and save as .pptx",
        )
    ]
    assert lyrics.ambiguous == [("Hay tha thu.pptx", ["CN-1.15 · Hãy tha thứ", "CN-1.16 · Hãy tha thứ"])]
    assert lyrics.unmatched == ["bai ca bac ai - tu duyen.pptx", "Khong co bai nay.pptx"]
    assert lyrics.songs_without_file == 1


def test_lyrics_already_in_the_library_are_kept(db, tmp_path):
    (tmp_path / "Tien toi.pptx").write_bytes(deck("1. Lời từ file"))
    run(db, "1,Tiến tới,,,Nhập lễ,NL-1.01,,,")
    song = songs_by_location(db)["NL-1.01"]
    song.lyrics = {"verses": [{"id": "verse_1", "label": "1", "slides": ["Lời đã sửa"]}], "chorus": None}
    song.presentation_sequence = ["verse_1"]
    db.commit()

    report = run(db, "2,Lên đền thánh,,,Nhập lễ,NL-1.02,,,", lyrics_folder=tmp_path)
    assert report.lyrics.imported == []
    db.expire_all()
    assert songs_by_location(db)["NL-1.01"].lyrics["verses"][0]["slides"] == ["Lời đã sửa"]


def test_command_writes_the_report(settings, tmp_path, capsys):
    source = tmp_path / "danh muc.csv"
    source.write_bytes(catalog("1,Tiến tới,,,Nhập lễ,NL-1.01,,,", "2,Cầu cho cha mẹ 9,,,Dân tộc,DT.1,,,"))
    (tmp_path / "pptx").mkdir()
    (tmp_path / "pptx" / "Tien toi.pptx").write_bytes(deck("1. Tiến tới bàn thờ"))
    target = tmp_path / "report.txt"

    args = argparse.Namespace(csv=str(source), lyrics_dir=str(tmp_path / "pptx"), replace=False, report=str(target))
    assert cli.import_catalog(settings, args) == 0

    printed = capsys.readouterr().out
    assert "Catalogue: 2 rows -> 1 songs added." in printed
    assert "  DT.1 · Cầu cho cha mẹ 9" not in printed
    details = target.read_text(encoding="utf-8")
    assert "  DT.1 · Cầu cho cha mẹ 9" in details
    assert "Lyrics: 1 songs filled from PowerPoint files; 0 songs have no file with their title." in details


def test_command_refuses_missing_files(settings, tmp_path, capsys):
    args = argparse.Namespace(csv=str(tmp_path / "none.csv"), lyrics_dir=None, replace=False, report=None)
    assert cli.import_catalog(settings, args) == 1
    assert "No file at" in capsys.readouterr().err

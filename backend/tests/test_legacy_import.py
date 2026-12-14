"""Importing lyrics from old PowerPoint files: structure found, proposals only, hostile files refused."""

from __future__ import annotations

import io
import zipfile

import pytest
from PIL import Image
from pptx import Presentation
from pptx.util import Inches, Pt

from thanhca.presentation.legacy import LegacyFileError, read_legacy_deck, split_label
from thanhca.routers import presentations as router

from helpers import error_of, song_id

PICTURE = "picture"


def _png() -> io.BytesIO:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 18), "white").save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


def add_text(slide, text: str, size: float = 80, top: float = 1.0, left: float = 0.2):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(12.9), Inches(5))
    for index, line in enumerate(text.split("\n")):
        paragraph = box.text_frame.paragraphs[0] if index == 0 else box.text_frame.add_paragraph()
        run = paragraph.add_run()
        run.text = line
        run.font.size = Pt(size)
    return box


def make_deck(*slides, hidden: tuple[int, ...] = ()) -> bytes:
    """Each slide: PICTURE, a text, or a list of (text, size, top) text boxes."""
    prs = Presentation()
    blank = prs.slide_layouts[6]
    for index, spec in enumerate(slides):
        slide = prs.slides.add_slide(blank)
        if spec == PICTURE:
            slide.shapes.add_picture(_png(), 0, 0, prs.slide_width, prs.slide_height)
        elif isinstance(spec, str):
            add_text(slide, spec)
        else:
            for text, size, top in spec:
                add_text(slide, text, size, top)
        if index in hidden:
            slide._element.set("show", "0")
    buffer = io.BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


def upload(client, data: bytes, name: str = "Bai-hat.pptx", **form):
    return client.post("/api/presentation-import", files={"file": (name, data, "application/octet-stream")}, data=form)


def replace_part(data: bytes, name: str, content: bytes) -> bytes:
    source = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            target.writestr(info.filename, content if info.filename == name else source.read(info.filename))
    return out.getvalue()


# --- Labels ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "chorus", "key", "rest"),
    [
        ("ĐK: Trời cao", True, "ĐK", "Trời cao"),
        ("Đ.K. Trời cao", True, "ĐK", "Trời cao"),
        ("Điệp khúc: Trời cao", True, "ĐK", "Trời cao"),
        ("ĐK2: Lời khác", False, "ĐK2", "Lời khác"),
        ("1. Trong đêm", False, "1", "Trong đêm"),
        ("3) Trong đêm", False, "3", "Trong đêm"),
        ("PK2: Xin cho", False, "2", "Xin cho"),
        ("Phiên khúc 3: Xin cho", False, "3", "Xin cho"),
        ("Kết: Amen", False, "Kết", "Amen"),
        ("ĐK", True, "ĐK", ""),
    ],
)
def test_labels_found_at_the_start_of_a_slide(text, chorus, key, rest):
    label = split_label(text)
    assert (label.chorus, label.key, label.rest) == (chorus, key, rest)


@pytest.mark.parametrize("text", ["Đền thờ Chúa", "2024: năm thánh", "10 điều răn", "Kết thúc: hết", "Dâng lễ vật"])
def test_ordinary_lyrics_are_not_labels(text):
    assert split_label(text) is None


# --- Structure ------------------------------------------------------------------------------


def test_a_one_song_file_becomes_verses_chorus_and_order(app, admin, sample_songs):
    data = make_deck(
        "ĐỂ CHÚA ĐẾN",
        "1. Lời một, slide một",
        "1. Lời một, slide hai",
        "ĐK: Điệp khúc",
        "2. Lời hai",
        "ĐK: Điệp khúc",
    )
    response = upload(admin, data)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["fileName"] == "Bai-hat.pptx"
    assert result["slideCount"] == 6
    assert result["warnings"] == []
    (segment,) = result["segments"]
    assert segment["title"] == "ĐỂ CHÚA ĐẾN"
    assert segment["lyrics"] == {
        "verses": [
            {"id": "verse_1", "label": "1", "slides": ["Lời một, slide một", "Lời một, slide hai"]},
            {"id": "verse_2", "label": "2", "slides": ["Lời hai"]},
        ],
        "chorus": {"id": "chorus", "label": "ĐK", "slides": ["Điệp khúc"]},
    }
    assert segment["presentationSequence"] == ["verse_1", "chorus", "verse_2", "chorus"]
    assert segment["warnings"] == [{"key": "warnings.titleSlideSkipped", "params": {"slide": 1}}]
    assert [(s["number"], s["role"], s["label"], s["blockId"]) for s in segment["slides"]] == [
        (1, "title", None, None),
        (2, "lyrics", "1", "verse_1"),
        (3, "lyrics", "1", "verse_1"),
        (4, "lyrics", "ĐK", "chorus"),
        (5, "lyrics", "2", "verse_2"),
        (6, "lyrics", "ĐK", "chorus"),
    ]
    # Nothing was saved.
    assert admin.get(f"/api/songs/{song_id(app, 125)}").json()["hasLyrics"] is False


def test_a_title_slide_with_the_composer_is_recognised_by_the_song_or_file_name(admin):
    slides = ("ĐỂ CHÚA ĐẾN\nLm. Thành Tâm", "ĐK: Để Chúa đến", "1. Đường con đi")

    (segment,) = read_legacy_deck(make_deck(*slides), file_name="De-Chua-Den.pptx").segments
    assert segment.slides[0].role == "title"
    assert segment.title == "ĐỂ CHÚA ĐẾN"
    assert segment.lyrics == {
        "verses": [{"id": "verse_1", "label": "1", "slides": ["Đường con đi"]}],
        "chorus": {"id": "chorus", "label": "ĐK", "slides": ["Để Chúa đến"]},
    }
    assert segment.warnings == [{"key": "warnings.titleSlideSkipped", "params": {"slide": 1}}]

    # The title of the song being imported works too, punctuation and accents aside.
    assert read_legacy_deck(make_deck(*slides), "Để Chúa Đến!").segments[0].slides[0].role == "title"
    result = upload(admin, make_deck(*slides), name="De_Chua_Den.pptx").json()
    assert result["segments"][0]["slides"][0]["role"] == "title"

    # Otherwise two lines may be lyrics: they are kept, and flagged for the admin to check.
    (unknown,) = read_legacy_deck(make_deck(*slides), "Bài khác", file_name="slides.pptx").segments
    assert unknown.slides[0].role == "lyrics"
    assert unknown.lyrics["verses"][0] == {"id": "verse_1", "label": "", "slides": ["ĐỂ CHÚA ĐẾN\nLm. Thành Tâm"]}
    assert {"key": "warnings.unlabeledStart", "params": {}} in unknown.warnings


def test_a_song_may_start_with_the_chorus_and_drop_labels_on_later_slides():
    deck = read_legacy_deck(
        make_deck(
            "\u00d0K:\u00a0Trời cao slide một",  # "Ð" (U+00D0) and a no-break space, as in old files
            "Trời cao slide hai",
            "PK1: Lời một",
            "ĐK: Trời cao slide một",
            "Trời cao slide hai",
        )
    )
    (segment,) = deck.segments
    assert segment.lyrics["chorus"]["slides"] == ["Trời cao slide một", "Trời cao slide hai"]
    assert segment.lyrics["verses"] == [{"id": "verse_1", "label": "1", "slides": ["Lời một"]}]
    assert segment.sequence == ["chorus", "verse_1", "chorus"]
    assert segment.warnings == []


def test_slide_boundaries_and_line_breaks_are_kept():
    data = make_deck("1. Dòng một\nDòng hai", "1. Slide hai")
    prs = Presentation(io.BytesIO(data))
    prs.slides[1].shapes[0].text_frame.paragraphs[0].add_line_break()
    prs.slides[1].shapes[0].text_frame.paragraphs[0].add_run().text = "sau ngắt dòng"
    buffer = io.BytesIO()
    prs.save(buffer)
    (segment,) = read_legacy_deck(buffer.getvalue()).segments
    assert segment.lyrics["verses"][0]["slides"] == ["Dòng một\nDòng hai", "Slide hai\nsau ngắt dòng"]


def test_text_is_read_top_to_bottom():
    deck = read_legacy_deck(make_deck([("ĐK: dòng dưới", 80, 4.0), ("ĐK: dòng trên", 80, 0.5)]))
    assert deck.segments[0].lyrics["chorus"]["slides"] == ["dòng trên\nĐK: dòng dưới"]


def test_differences_between_repeats_are_reported():
    deck = read_legacy_deck(make_deck("ĐK: Điệp khúc", "1. Lời một", "ĐK: Điệp khúc khác", "1. Lời một sửa"))
    segment = deck.segments[0]
    assert segment.sequence == ["chorus", "verse_1", "chorus", "verse_1"]
    assert {warning["key"] for warning in segment.warnings} == {"warnings.chorusDiffers", "warnings.verseDiffers"}


def test_songs_without_labels_or_starting_without_one_are_flagged():
    no_labels = read_legacy_deck(make_deck("Một đoạn", "Đoạn nữa")).segments[0]
    assert no_labels.lyrics == {
        "verses": [{"id": "verse_1", "label": "", "slides": ["Một đoạn", "Đoạn nữa"]}],
        "chorus": None,
    }
    assert no_labels.warnings == [{"key": "warnings.noLabels", "params": {}}]
    late_label = read_legacy_deck(make_deck("Mở đầu không nhãn", "ĐK: Điệp khúc")).segments[0]
    assert late_label.warnings == [{"key": "warnings.unlabeledStart", "params": {}}]


def test_a_weekly_deck_is_split_into_songs(app, admin, sample_songs):
    data = make_deck(
        "THỨ NĂM TUẦN II\nMÙA VỌNG",
        [("NHẬP LỄ: BÀI MỘT", 40, 0.1), ("ĐK: Điệp khúc bài một", 80, 0.9)],
        "1. Lời bài một",
        PICTURE,
        [("Đáp ca: Tv 1", 30, 0.1), ("Phúc thay người", 88, 0.9)],
        "Alleluia! Alleluia! Lời tung hô.",
        PICTURE,
        [("HIỆP LỄ: BÀI HAI", 40, 0.1), ("1. Lời bài hai", 80, 0.9)],
        "ĐK: Điệp khúc bài hai",
        "Ghi chú ẩn",
        hidden=(9,),
    )
    result = upload(admin, data, songId=str(song_id(app, 125))).json()
    assert [(s["section"], s["title"]) for s in result["segments"]] == [("nhap_le", "BÀI MỘT"), ("hiep_le", "BÀI HAI")]
    assert result["suggestedSegment"] == 0  # no title matches: the first song with a heading
    assert result["warnings"] == [
        {"key": "warnings.severalSongs", "params": {"count": 2}},
        {"key": "warnings.hiddenSlidesSkipped", "params": {"count": 1}},
        {"key": "warnings.emptySlidesSkipped", "params": {"count": 2}},
    ]
    # The title typed in the song form picks the song (accents and case do not matter).
    assert upload(admin, data, title="Bài hai").json()["suggestedSegment"] == 1
    first, second = result["segments"]
    assert (first["firstSlide"], first["lastSlide"]) == (2, 3)
    assert first["lyrics"]["chorus"]["slides"] == ["Điệp khúc bài một"]
    assert first["presentationSequence"] == ["chorus", "verse_1"]
    assert second["presentationSequence"] == ["verse_1", "chorus"]


def test_the_song_being_imported_is_preselected_in_a_weekly_deck():
    data = make_deck(
        [("NHẬP LỄ: BÀI MỘT", 40, 0.1), ("ĐK: Một", 80, 0.9)],
        PICTURE,
        [("KẾT LỄ: Xin Dâng Lời Cảm Tạ", 40, 0.1), ("ĐK: Hai", 80, 0.9)],
    )
    assert read_legacy_deck(data, "Xin dâng lời cảm tạ").suggested == 1


def test_a_lyric_line_starting_like_a_section_name_is_not_a_heading():
    (segment,) = read_legacy_deck(make_deck("Dâng lễ vật lên Chúa", "Xin Chúa nhận lời")).segments
    assert segment.section is None
    assert segment.lyrics["verses"][0]["slides"] == ["Dâng lễ vật lên Chúa", "Xin Chúa nhận lời"]


# --- Refused files ----------------------------------------------------------------------------


def test_files_that_are_not_powerpoint_are_refused(admin):
    response = upload(admin, b"just some text", name="notes.txt")
    assert response.status_code == 422
    assert error_of(response) == {"message": "errors.pptxType", "params": {"name": "notes.txt"}}

    old_format = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100
    assert error_of(upload(admin, old_format, name="old.ppt"))["message"] == "errors.pptxOldFormat"

    word = io.BytesIO()
    with zipfile.ZipFile(word, "w") as archive:
        archive.writestr("word/document.xml", "<w:document/>")
    assert error_of(upload(admin, word.getvalue(), name="letter.docx"))["message"] == "errors.pptxType"


def test_damaged_or_hostile_files_are_refused():
    deck = make_deck("ĐK: Lời")
    with pytest.raises(LegacyFileError) as damaged:
        read_legacy_deck(deck[: len(deck) // 2])
    assert damaged.value.key == "errors.pptxInvalid"

    laughs = (
        b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>'
        b"<p:sld xmlns:p='http://schemas.openxmlformats.org/presentationml/2006/main'>&lol2;</p:sld>"
    )
    with pytest.raises(LegacyFileError) as entities:
        read_legacy_deck(replace_part(deck, "ppt/slides/slide1.xml", laughs))
    assert entities.value.key == "errors.pptxInvalid"

    # A small file that unpacks to more than the limit (a "zip bomb").
    bomb = b"<p:sld xmlns:p='http://schemas.openxmlformats.org/presentationml/2006/main'>" + b" " * (21 * 1024 * 1024)
    with pytest.raises(LegacyFileError) as too_big:
        read_legacy_deck(replace_part(deck, "ppt/slides/slide1.xml", bomb + b"</p:sld>"))
    assert too_big.value.key == "errors.pptxInvalid"


def test_a_file_without_lyrics_is_refused(admin):
    response = upload(admin, make_deck(PICTURE, PICTURE), name="logo.pptx")
    assert response.status_code == 422
    assert error_of(response) == {"message": "errors.pptxNoLyrics", "params": {"name": "logo.pptx"}}


def test_files_over_the_size_limit_are_refused(admin, monkeypatch):
    monkeypatch.setattr(router, "MAX_IMPORT_BYTES", 1000)
    response = upload(admin, make_deck("ĐK: Lời"))
    assert response.status_code == 413
    assert error_of(response) == {"message": "errors.fileTooLarge", "params": {"name": "Bai-hat.pptx", "size": "0 MB"}}


def test_only_admins_can_import(member, anonymous):
    data = make_deck("ĐK: Lời")
    assert upload(member, data).status_code == 403
    assert upload(anonymous, data).status_code == 401

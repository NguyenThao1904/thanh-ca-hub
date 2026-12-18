"""The PowerPoint engine: text fitting, slide order, styles, and what the file contains."""

from __future__ import annotations

import dataclasses
import io
import re
import zipfile

import pytest
from PIL import Image
from pptx import Presentation
from pptx.oxml.ns import qn
from pptx.util import Emu

from thanhca.presentation import fit
from thanhca.presentation.content import SongContent, WeeklyContent, framed_alleluia, label_prefix, resolve_slides
from thanhca.presentation.measure import measure_lyrics
from thanhca.presentation.render import render_presentation
from thanhca.presentation.templates import TEMPLATES, get_template
from thanhca.presentation.templates.base import COVER, SECTIONS, SEPARATOR
from thanhca.text import clean_lyrics

BODY = fit.Area(width=(40 / 3 - 0.4 - 0.2) * 72, height=(7.5 - 0.16 - 0.1) * 72)
STYLE = fit.TextStyle(char_spacing=-3)
HEADING = re.compile(r"(NHẬP LỄ|ĐÁP CA|DÂNG LỄ|HIỆP LỄ|KẾT LỄ)(?::| \||$)")


# --- Fitting --------------------------------------------------------------------------------


def test_sizes_go_down_two_points_at_a_time_to_the_minimum():
    assert fit.sizes(80, 72) == [80, 78, 76, 74, 72]
    assert fit.sizes(40, 40) == [40]


def test_short_lyrics_use_the_preferred_size():
    assert fit.fit_text("Trời cao hãy đổ sương xuống", STYLE, BODY, 80, 72) == [
        fit.FittedText("Trời cao hãy đổ sương xuống", 80)
    ]


def test_vietnamese_letters_are_measured_with_their_real_width():
    # Horned letters are wider than the plain ones in Arial Bold.
    plain = fit.text_width("u o U O", 80, fit.TextStyle())
    horned = fit.text_width("ư ơ Ư Ơ", 80, fit.TextStyle())
    assert horned > plain * 1.1


def test_wrapping_is_greedy_at_spaces():
    width = fit.text_width("một hai ba", 80, fit.TextStyle())
    assert fit.wrap("một hai ba bốn năm", 80, fit.TextStyle(), width) == ["một hai ba", "bốn năm"]


def test_text_that_does_not_fit_at_the_minimum_is_split_never_shrunk():
    sentence = "Xin cho lòng chúng con luôn mở rộng chờ mong Chúa đến."
    text = " ".join([sentence] * 6)
    fitted = fit.fit_text(text, STYLE, BODY, 80, 72)
    assert len(fitted) > 1
    assert all(part.size >= 72 for part in fitted)
    assert all(fit.fits(part.text, part.size, STYLE, BODY) for part in fitted)
    # Nothing is lost or reordered, and slides end at the end of a sentence.
    assert " ".join(part.text for part in fitted) == text
    assert all(part.text.endswith(".") for part in fitted)


def test_a_line_break_is_the_preferred_place_to_split():
    stanza = "Dòng thứ nhất của đoạn\nDòng thứ hai của đoạn\nDòng thứ ba của đoạn"
    fitted = fit.fit_text(f"{stanza}\n{stanza}\n{stanza}", STYLE, BODY, 80, 72)
    assert len(fitted) > 1
    assert all(part.text.startswith("Dòng") and part.text.endswith("đoạn") for part in fitted)


def test_line_breaks_are_kept_inside_a_slide():
    assert fit.fit_text("Một\nHai", STYLE, BODY, 80, 72)[0].text == "Một\nHai"


# --- Content ----------------------------------------------------------------------------------


LYRICS = {
    "verses": [
        {"id": "verse_1", "label": "1", "slides": ["Lời một A", "Lời một B"]},
        {"id": "verse_2", "label": "2", "slides": ["Lời hai"]},
    ],
    "chorus": {"id": "chorus", "label": "ĐK", "slides": ["Điệp khúc A", "Điệp khúc B"]},
}


def test_the_sequence_is_followed_exactly_with_every_slide_of_each_block():
    slides = resolve_slides(LYRICS, ["chorus", "verse_1", "chorus", "verse_2", "unknown", "chorus"])
    assert [slide.text for slide in slides] == [
        "Điệp khúc A",
        "Điệp khúc B",
        "Lời một A",
        "Lời một B",
        "Điệp khúc A",
        "Điệp khúc B",
        "Lời hai",
        "Điệp khúc A",
        "Điệp khúc B",
    ]
    assert [slide.first_of_block for slide in slides[:4]] == [True, False, True, False]
    assert slides[0].chorus and not slides[2].chorus
    assert slides[1].number_in_block == 2


def test_labels_are_written_like_in_the_choirs_decks():
    assert label_prefix("1") == "1. "
    assert label_prefix("ĐK") == "ĐK: "
    assert label_prefix("Kết") == "Kết: "
    assert label_prefix("") == ""


def test_old_slide_text_is_cleaned():
    assert clean_lyrics("\u00d0K:\u00a0 Trời  cao\r\n\r\n\r\nhãy đổ\u200b ") == "ĐK: Trời cao\n\nhãy đổ"


# --- Rendering ---------------------------------------------------------------------------------


def song(section: str, title: str, lyrics=LYRICS, sequence=("chorus", "verse_1", "chorus")) -> SongContent:
    return SongContent(section, 1, title, "NL-1.01", tuple(resolve_slides(lyrics, list(sequence))))


def week(**songs: SongContent | tuple[SongContent, ...]) -> WeeklyContent:
    """A week with one song per section, or the songs given (a tuple for several Hiệp lễ songs)."""
    sections = {"nhap_le": "Trời cao", "dang_le": "Lễ dâng", "hiep_le": "Để Chúa đến", "ket_le": "Ngày đó"}
    contents = {}
    for section, title in sections.items():
        given = songs.get(section) or song(section, title)
        contents[section] = given if isinstance(given, tuple) else (given,)
    return WeeklyContent(contents, "Tv 144", "Chúa nhân ái và từ bi.", "Alleluia! Alleluia! Lời tung hô. Alleluia!")


def slide_text(slide) -> str:
    return " | ".join(shape.text_frame.text for shape in slide.shapes if shape.has_text_frame)


def texts(prs) -> list[str]:
    return [slide_text(slide) for slide in prs.slides]


@pytest.mark.parametrize("template", TEMPLATES.values(), ids=lambda t: t.id)
def test_every_template_renders_its_structure_in_liturgical_order(template):
    result = render_presentation(week(), template)
    prs = Presentation(io.BytesIO(result.data))
    assert (prs.slide_width, prs.slide_height) == (Emu(12192000), Emu(6858000))  # 16:9
    assert result.slide_count == len(prs.slides)
    assert result.warnings == []

    headings = [HEADING.match(text).group(1) for text in texts(prs) if HEADING.match(text)]
    assert headings == ["NHẬP LỄ", "ĐÁP CA", "DÂNG LỄ", "HIỆP LỄ", "KẾT LỄ"]
    separators = sum(1 for slide in prs.slides if any(shape.shape_type == 13 for shape in slide.shapes))
    assert separators == template.structure.count(SEPARATOR)
    assert template.structure[0] == COVER
    assert [item for item in template.structure if item in SECTIONS] == list(SECTIONS)


def is_separator(slide) -> bool:
    return any(shape.shape_type == 13 for shape in slide.shapes)


@pytest.mark.parametrize("template", TEMPLATES.values(), ids=lambda t: t.id)
def test_several_hiep_le_songs_follow_each_other_with_the_logo_between(template):
    communion = (song("hiep_le", "Để Chúa đến"), song("hiep_le", "Tình Chúa"), song("hiep_le", "Bánh trường sinh"))
    prs = Presentation(io.BytesIO(render_presentation(week(hiep_le=communion), template).data))
    one = Presentation(io.BytesIO(render_presentation(week(), template).data))
    added = len(communion[1].slides) + len(communion[2].slides)
    # The second and the third song, each after a separator.
    assert len(prs.slides) == len(one.slides) + added + 2

    hiep_le = [text.split(" | ")[0] for text in texts(prs) if text.startswith("HIỆP LỄ: ")]
    assert hiep_le == ["HIỆP LỄ: ĐỂ CHÚA ĐẾN", "HIỆP LỄ: TÌNH CHÚA", "HIỆP LỄ: BÁNH TRƯỜNG SINH"]
    starts = [index for index, text in enumerate(texts(prs)) if text.startswith("HIỆP LỄ: ")]
    assert all(is_separator(prs.slides[start - 1]) for start in starts)
    end_of_first = starts[0] + len(communion[0].slides) - 1
    assert texts(prs)[end_of_first] and starts[1] == end_of_first + 2

    together = dataclasses.replace(template, separator_between_songs=False)
    prs = Presentation(io.BytesIO(render_presentation(week(hiep_le=communion), together).data))
    assert len(prs.slides) == len(one.slides) + added
    starts = [index for index, text in enumerate(texts(prs)) if text.startswith("HIỆP LỄ: ")]
    assert [is_separator(prs.slides[start - 1]) for start in starts] == [True, False, False]


def test_sunday_differs_by_its_first_slide_and_a_separator_before_alleluia():
    thu_nam, cn = get_template("THU_NAM"), get_template("CN")
    assert (thu_nam.day_name, cn.day_name) == ("Thứ Năm", "CN")
    assert (thu_nam.version, cn.version) == ("THU_NAM_v4", "CN_v4")
    assert cn.cover.lines == () and cn.cover.note == ""
    assert thu_nam.cover.lines and thu_nam.cover.note
    # Thursday: Đáp ca and Alleluia follow each other; Sunday: the logo between them.
    assert thu_nam.structure[3:5] == ("dap_ca", "alleluia")
    assert cn.structure[3:6] == ("dap_ca", SEPARATOR, "alleluia")
    different = {"id", "version", "day_name", "title", "cover", "structure"}
    for field in dataclasses.fields(thu_nam):
        if field.name not in different:
            assert getattr(thu_nam, field.name) == getattr(cn, field.name), field.name

    thu_nam_deck = Presentation(io.BytesIO(render_presentation(week(), thu_nam).data))
    cn_deck = Presentation(io.BytesIO(render_presentation(week(), cn).data))
    thursday, sunday = texts(thu_nam_deck), texts(cn_deck)
    alleluia = next(index for index, text in enumerate(thursday) if text.startswith("Alleluia!"))
    assert sunday[1:] == [*thursday[1:alleluia], "", *thursday[alleluia:]]
    assert sunday[alleluia] == ""  # the separator picture
    assert thursday[0] == "THỨ NĂM TUẦN …\nMÙA …\nNĂM …"
    assert len(cn_deck.slides[0].shapes) == 0
    assert not cn_deck.slides[0].has_notes_slide


def picture_fill(slide):
    """The picture the slide's own background is filled with, as (picture, <a:blipFill>)."""
    fill = slide._element.find(f"{qn('p:cSld')}/{qn('p:bg')}/{qn('p:bgPr')}/{qn('a:blipFill')}")
    if fill is None:
        return None, None
    blip = fill.find(qn("a:blip"))
    return slide.part.related_part(blip.get(qn("r:embed"))).blob, fill


def jpeg(width: int, height: int, color: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, "JPEG")
    return buffer.getvalue()


@pytest.mark.parametrize("template", TEMPLATES.values(), ids=lambda t: t.id)
def test_a_picture_fills_the_background_of_the_first_slide_only(template):
    picture = jpeg(320, 180, "red")
    data = render_presentation(week(), template, cover_image=picture).data
    prs = Presentation(io.BytesIO(data))
    blob, fill = picture_fill(prs.slides[0])
    assert blob == picture
    assert fill.find(f"{qn('a:stretch')}/{qn('a:fillRect')}") is not None
    # <p:bg> comes before the shapes, as PowerPoint expects.
    assert prs.slides[0]._element.cSld[0].tag == qn("p:bg")
    assert all(picture_fill(slide)[0] is None for slide in list(prs.slides)[1:])
    # The text on the first slide stays as it is without the picture.
    plain = Presentation(io.BytesIO(render_presentation(week(), template).data))
    assert texts(prs) == texts(plain)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        content_types = archive.read("[Content_Types].xml").decode()
    assert 'Extension="jpeg"' in content_types or 'Extension="jpg"' in content_types


def test_the_file_title_can_be_given():
    data = render_presentation(week(), get_template("CN"), title="CN 21-12 Giáng Sinh").data
    assert Presentation(io.BytesIO(data)).core_properties.title == "CN 21-12 Giáng Sinh"
    assert Presentation(io.BytesIO(render_presentation(week(), get_template("CN")).data)).core_properties.title == "CN"


def test_song_slides_have_heading_labels_and_italic_choruses():
    prs = Presentation(io.BytesIO(render_presentation(week(), get_template("THU_NAM")).data))
    first = prs.slides[1]
    heading, body = [shape for shape in first.shapes if shape.has_text_frame]
    assert heading.text_frame.text == "NHẬP LỄ: TRỜI CAO"
    heading_run = heading.text_frame.paragraphs[0].runs[0]
    assert str(heading_run.font.color.rgb) == "FFFF00"
    assert heading_run.font.bold is True
    assert heading_run.font.size.pt == 40

    assert body.text_frame.text == "ĐK: Điệp khúc A"
    chorus_run = body.text_frame.paragraphs[0].runs[0]
    assert chorus_run.font.italic is True
    assert chorus_run.font.size.pt == 80
    assert str(chorus_run.font.color.rgb) == "FFFFFF"
    verse = next(s for s in prs.slides[3].shapes if s.has_text_frame)
    assert verse.text_frame.text == "1. Lời một A"
    assert verse.text_frame.paragraphs[0].runs[0].font.italic is False


def test_every_run_is_editable_arial_in_vietnamese_without_autofit():
    data = render_presentation(week(), get_template("CN")).data
    prs = Presentation(io.BytesIO(data))
    for slide in prs.slides:
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            body = shape.text_frame._txBody
            assert body.find(qn("a:bodyPr")).find(qn("a:noAutofit")) is not None
            for run in body.iter(qn("a:r")):
                properties = run.find(qn("a:rPr"))
                assert properties.get("lang") == "vi-VN"
                assert properties.find(qn("a:latin")).get("typeface") == "Arial"
                assert properties.find(qn("a:cs")).get("typeface") == "Arial"


def test_line_breaks_become_separate_paragraphs():
    content = week()
    content = WeeklyContent(content.songs, "", "Dòng một\nDòng hai", content.alleluia_text)
    prs = Presentation(io.BytesIO(render_presentation(content, get_template("THU_NAM")).data))
    slide = next(slide for slide in prs.slides if "Dòng một" in slide_text(slide))
    heading, body = [shape for shape in slide.shapes if shape.has_text_frame]
    assert heading.text_frame.text == "ĐÁP CA"  # no reference typed
    assert [paragraph.text for paragraph in body.text_frame.paragraphs] == ["Dòng một", "Dòng hai"]


def test_alleluia_is_highlighted_in_yellow():
    prs = Presentation(io.BytesIO(render_presentation(week(), get_template("THU_NAM")).data))
    slide = next(slide for slide in prs.slides if slide_text(slide).startswith("Alleluia!"))
    runs = [run for shape in slide.shapes if shape.has_text_frame for run in shape.text_frame.paragraphs[0].runs]
    colours = {run.text: str(run.font.color.rgb) for run in runs}
    assert colours["Alleluia!"] == "FFFF00"
    assert colours[" Lời tung hô. "] == "FFFFFF"


@pytest.mark.parametrize(
    ("typed", "slide"),
    [
        # Only the verse typed: the Alleluias are added around it.
        ("Chúa phán: “Nếu ai yêu mến Thầy”.", "Alleluia! Alleluia! Chúa phán: “Nếu ai yêu mến Thầy”. Alleluia!"),
        # Typed with them, as before they were added: not twice.
        ("Alleluia! Alleluia! Lời tung hô. Alleluia!", "Alleluia! Alleluia! Lời tung hô. Alleluia!"),
        (
            "ALLELUIA, alleluia.\nChúa phán:\n“Nếu ai”.\nAlleluia.",
            "Alleluia! Alleluia! Chúa phán:\n“Nếu ai”. Alleluia!",
        ),
        ("Allelúia! Câu. Allelúia", "Alleluia! Alleluia! Câu. Alleluia!"),
        # An Alleluia inside the verse stays.
        ("Hãy hát Alleluia mừng Chúa.", "Alleluia! Alleluia! Hãy hát Alleluia mừng Chúa. Alleluia!"),
        ("Alleluia!", "Alleluia! Alleluia! Alleluia!"),
    ],
)
def test_the_alleluia_verse_is_sung_between_alleluias(typed, slide):
    template = get_template("THU_NAM")
    assert (template.alleluia_opening, template.alleluia_closing) == ("Alleluia! Alleluia!", "Alleluia!")
    assert get_template("CN").alleluia_opening == template.alleluia_opening
    assert framed_alleluia(typed, template.alleluia_opening, template.alleluia_closing) == slide
    # A template without them shows the text as typed.
    assert framed_alleluia(f" {typed} ", "", "") == typed


def test_the_alleluias_added_are_yellow_on_the_slide():
    content = dataclasses.replace(week(), alleluia_text="Chúa phán: “Nếu ai yêu mến Thầy\nthì sẽ giữ lời Thầy”.")
    prs = Presentation(io.BytesIO(render_presentation(content, get_template("CN")).data))
    slide = next(slide for slide in prs.slides if slide_text(slide).startswith("Alleluia! Alleluia!"))
    (body,) = [shape for shape in slide.shapes if shape.has_text_frame]
    first, last = body.text_frame.paragraphs
    assert [(run.text, str(run.font.color.rgb)) for run in first.runs] == [
        ("Alleluia!", "FFFF00"),
        (" ", "FFFFFF"),
        ("Alleluia!", "FFFF00"),
        (" Chúa phán: “Nếu ai yêu mến Thầy", "FFFFFF"),
    ]
    assert [(run.text, str(run.font.color.rgb)) for run in last.runs] == [
        ("thì sẽ giữ lời Thầy”. ", "FFFFFF"),
        ("Alleluia!", "FFFF00"),
    ]


def test_a_slide_too_long_for_one_slide_is_split_and_reported():
    long_verse = " ".join(["Xin cho lòng chúng con luôn mở rộng chờ mong Chúa đến."] * 5)
    lyrics = {"verses": [{"id": "verse_1", "label": "1", "slides": [long_verse]}], "chorus": None}
    result = render_presentation(
        week(hiep_le=song("hiep_le", "Để Chúa đến", lyrics, ["verse_1"])), get_template("THU_NAM")
    )
    assert len(result.warnings) == 1
    warning = result.warnings[0]
    assert warning["key"] == "warnings.slideSplit"
    assert warning["params"]["section"] == "HIỆP LỄ"
    assert warning["params"]["title"] == "Để Chúa đến"
    assert warning["params"]["count"] >= 2
    prs = Presentation(io.BytesIO(result.data))
    sizes = {
        run.font.size.pt
        for slide in prs.slides
        for shape in slide.shapes
        if shape.has_text_frame
        for paragraph in shape.text_frame.paragraphs
        for run in paragraph.runs
        if "chờ mong" in run.text
    }
    assert min(sizes) >= 72


def test_the_file_has_no_personal_data_or_leftovers():
    data = render_presentation(week(), get_template("THU_NAM")).data
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        core = archive.read("docProps/core.xml").decode()
        app = archive.read("docProps/app.xml").decode()
    assert not any("thumbnail" in name or "printerSettings" in name for name in names)
    assert len([name for name in names if name.startswith("ppt/slideLayouts/slideLayout")]) == 1
    assert "<dc:creator>Thánh Ca Hub</dc:creator>" in core
    assert "<cp:keywords>THU_NAM_v4</cp:keywords>" in core
    assert "<PresentationFormat>Widescreen</PresentationFormat>" in app

    prs = Presentation(io.BytesIO(data))
    master = prs.slide_master
    assert str(master.background.fill.fore_color.rgb) == "002060"
    assert prs.slides[0].notes_slide.notes_text_frame.text.startswith("Điền phần còn thiếu")


# --- Hints for the lyrics editor ------------------------------------------------------------


def lyric_sizes(prs, words: str) -> list[float]:
    """Font size of every slide whose text contains the words, in deck order."""
    return [
        shape.text_frame.paragraphs[0].runs[0].font.size.pt
        for slide in prs.slides
        for shape in slide.shapes
        if shape.has_text_frame and words in shape.text_frame.text
    ]


def test_the_editor_hint_matches_the_generated_deck():
    long_verse = " ".join(["Xin cho lòng chúng con luôn mở rộng chờ mong Chúa đến."] * 5)
    medium = "Trời cao hãy đổ sương xuống, và ngàn mây hãy mưa Đấng Chính Trực, đất mở ra cho Đấng Cứu Độ"
    lyrics = {
        "verses": [{"id": "verse_1", "label": "1", "slides": [long_verse, medium]}],
        "chorus": {"id": "chorus", "label": "ĐK", "slides": ["Điệp khúc ngắn"]},
    }
    sequence = ["chorus", "verse_1", "chorus"]
    template = get_template("THU_NAM")
    result = render_presentation(week(hiep_le=song("hiep_le", "Để Chúa đến", lyrics, sequence)), template)
    prs = Presentation(io.BytesIO(result.data))
    hints = {(hint.block_id, hint.index): hint for hint in measure_lyrics(lyrics, sequence, "Để Chúa đến", [template])}

    split = hints[("verse_1", 0)]
    assert split.parts == result.warnings[0]["params"]["count"] > 1
    assert split.size == min(lyric_sizes(prs, "chờ mong"))
    assert hints[("verse_1", 1)].parts == 1
    assert [hints[("verse_1", 1)].size] == lyric_sizes(prs, "ngàn mây")
    # The chorus is sung twice; its first slide opens the song, under the heading.
    assert hints[("chorus", 0)].parts == 1
    assert {hints[("chorus", 0)].size} == set(lyric_sizes(prs, "Điệp khúc ngắn"))


def test_the_hint_reports_the_least_room_over_both_templates():
    text = "Lời ca vừa đủ dài để thấy sự khác nhau giữa hai mẫu khi có tiêu đề ở trên cùng của slide"
    lyrics = {"verses": [{"id": "verse_1", "label": "1", "slides": [text]}], "chorus": None}
    both = measure_lyrics(lyrics, ["verse_1"], "Một tựa bài khá dài để tiêu đề chiếm chỗ")
    each = [
        measure_lyrics(lyrics, ["verse_1"], "Một tựa bài khá dài để tiêu đề chiếm chỗ", [template])[0]
        for template in TEMPLATES.values()
    ]
    assert both[0].parts == max(hint.parts for hint in each)
    assert both[0].size == min(hint.size for hint in each if hint.parts == both[0].parts)


def test_hints_skip_what_cannot_be_saved_and_stop_at_the_time_budget():
    lyrics = {
        "verses": [{"id": "verse_1", "label": "1", "slides": ["", "x " * 600, "Một\n" * 13, "Lời thường"]}],
        "chorus": None,
    }
    hints = measure_lyrics(lyrics, ["verse_1"], "Bài")
    assert [(hint.block_id, hint.index) for hint in hints] == [("verse_1", 3)]
    assert measure_lyrics(lyrics, ["verse_1"], "Bài", budget=0) == []

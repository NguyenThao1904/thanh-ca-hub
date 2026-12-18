"""Weekly PowerPoint decks: the form's input, drafts, generation, file names, cover pictures, history,
downloads."""

from __future__ import annotations

import io
from datetime import timedelta

import pytest
from PIL import Image
from pptx import Presentation
from pptx.oxml.ns import qn
from sqlalchemy import func, select

from thanhca.models import AuditLog, PresentationImage, Song, WeeklyPresentation, WeeklyPresentationSong
from thanhca.services import presentations as service

from helpers import error_of

SECTIONS = ("nhapLe", "dangLe", "hiepLe", "ketLe")


def lyrics_for(name: str) -> dict:
    return {
        "lyrics": {
            "verses": [{"id": "verse_1", "label": "1", "slides": [f"{name} lời một", f"{name} lời một tiếp"]}],
            "chorus": {"id": "chorus", "label": "ĐK", "slides": [f"{name} điệp khúc"]},
        },
        "presentationSequence": ["chorus", "verse_1", "chorus"],
    }


@pytest.fixture
def week_songs(app, admin, sample_songs) -> dict[str, int]:
    """Four songs with presentation lyrics, one per song section."""
    with app.state.db.session() as session:
        ids = list(session.scalars(select(Song.id).order_by(Song.id).limit(4)))
    for index, song in enumerate(ids):
        assert admin.put(f"/api/songs/{song}/lyrics", json=lyrics_for(f"Bài {index + 1}")).status_code == 200
    return dict(zip(SECTIONS, ids, strict=True))


@pytest.fixture
def communion_songs(app, admin, week_songs) -> list[int]:
    """Two more songs with presentation lyrics, to sing after the first Hiệp lễ song."""
    with app.state.db.session() as session:
        ids = list(
            session.scalars(select(Song.id).where(Song.id.not_in(week_songs.values())).order_by(Song.id).limit(2))
        )
    for index, song in enumerate(ids):
        assert admin.put(f"/api/songs/{song}/lyrics", json=lyrics_for(f"Hiệp {index + 2}")).status_code == 200
    return ids


def more_song_rows(app) -> list[tuple[int, str, int, int]]:
    with app.state.db.session() as session:
        rows = session.scalars(select(WeeklyPresentationSong).order_by(WeeklyPresentationSong.id))
        return [(row.presentation_id, row.section, row.position, row.song_id) for row in rows]


def week_input(songs: dict[str, int], **overrides) -> dict:
    values = {
        **songs,
        "dapCaTitle": "Tv 144",
        "dapCaText": "Chúa nhân ái và từ bi,\nchậm bất bình và giàu ân sủng.",
        "alleluiaText": "Alleluia! Alleluia! Lời tung hô Tin Mừng. Alleluia!",
    }
    values.update(overrides)
    return values


def generate(client, songs, presentation_type="THU_NAM", presentation_id=None, **overrides):
    body = {**week_input(songs, **overrides), "presentationType": presentation_type}
    if presentation_id is not None:
        body["presentationId"] = presentation_id
    return client.post("/api/presentations/generate", json=body)


def save_draft(client, values: dict, presentation_type="THU_NAM", presentation_id=None, **settings):
    body = {**values, "presentationType": presentation_type, **settings}
    if presentation_id is not None:
        body["presentationId"] = presentation_id
    return client.post("/api/presentations/draft", json=body)


def song_title(app, song: int) -> str:
    with app.state.db.session() as session:
        return session.get(Song, song).title


def audit_actions(app) -> list[str]:
    with app.state.db.session() as session:
        statement = select(AuditLog.action).where(AuditLog.entity_type == "presentation").order_by(AuditLog.id)
        return list(session.scalars(statement))


def deck(client, presentation_id: int, generation: dict) -> Presentation:
    response = client.get(f"/api/presentations/{presentation_id}/files/{generation['id']}")
    assert response.status_code == 200
    return Presentation(io.BytesIO(response.content))


def slide_texts(prs: Presentation) -> list[str]:
    return [" | ".join(shape.text_frame.text for shape in slide.shapes if shape.has_text_frame) for slide in prs.slides]


def png(width: int, height: int, color="red", mode="RGB") -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, (width, height), color).save(buffer, "PNG")
    return buffer.getvalue()


def upload_picture(client, data: bytes, name="bìa.png"):
    return client.post("/api/presentation-images", files={"file": (name, data, "image/png")})


def background_picture(prs: Presentation, slide_index: int = 0) -> Image.Image | None:
    """The picture fill of a slide's own background, if it has one."""
    slide = prs.slides[slide_index]
    blip = slide._element.find(f"{qn('p:cSld')}/{qn('p:bg')}/{qn('p:bgPr')}/{qn('a:blipFill')}/{qn('a:blip')}")
    if blip is None:
        return None
    return Image.open(io.BytesIO(slide.part.related_part(blip.get(qn("r:embed"))).blob))


def test_one_click_makes_one_deck_from_the_week(app, admin, week_songs):
    response = generate(admin, week_songs, "THU_NAM")
    assert response.status_code == 200, response.text
    week = response.json()
    assert week["revision"] == 1
    assert week["nhapLe"]["id"] == week_songs["nhapLe"]
    assert week["nhapLe"]["hasLyrics"] is True
    assert [song["id"] for song in week["hiepLe"]] == [week_songs["hiepLe"]]
    assert week["dapCaTitle"] == "Tv 144"

    (thu_nam,) = week["generations"]
    assert thu_nam["presentationType"] == "THU_NAM"
    assert thu_nam["status"] == "succeeded"
    assert thu_nam["fileName"] == "Thứ Năm.pptx"
    assert thu_nam["templateVersion"] == "THU_NAM_v4"
    assert thu_nam["current"] is True
    assert thu_nam["coverImageId"] is None

    # cover, 4 slides per song x 4 songs (ĐK, 1, 1 tiếp, ĐK), Đáp ca, Alleluia, separators.
    assert thu_nam["slideCount"] == 1 + 4 * 4 + 1 + 1 + 4
    prs = deck(admin, week["id"], thu_nam)
    texts = slide_texts(prs)
    assert texts[0] == "THỨ NĂM TUẦN …\nMÙA …\nNĂM …"
    assert texts[1].startswith("NHẬP LỄ: ")
    assert texts[1].endswith("ĐK: Bài 1 điệp khúc")
    assert texts[2:5] == ["1. Bài 1 lời một", "1. Bài 1 lời một tiếp", "ĐK: Bài 1 điệp khúc"]
    assert texts[5] == ""  # the separator picture
    assert texts[6] == "ĐÁP CA: TV 144 | Chúa nhân ái và từ bi,\nchậm bất bình và giàu ân sủng."
    assert texts[7] == "Alleluia! Alleluia! Lời tung hô Tin Mừng. Alleluia!"
    assert prs.core_properties.title == "Thứ Năm"


def test_the_sunday_deck_has_an_empty_first_slide_and_the_logo_before_alleluia(app, admin, week_songs):
    thu_nam = generate(admin, week_songs, "THU_NAM").json()
    week = generate(admin, week_songs, "CN", presentation_id=thu_nam["id"]).json()
    cn, first = week["generations"]
    assert (cn["presentationType"], cn["fileName"], cn["templateVersion"]) == ("CN", "CN.pptx", "CN_v4")
    assert cn["slideCount"] == first["slideCount"] + 1
    cn_deck, thu_nam_deck = deck(admin, week["id"], cn), deck(admin, week["id"], first)
    assert slide_texts(cn_deck)[0] == ""
    assert not cn_deck.slides[0].shapes
    assert not cn_deck.slides[0].has_notes_slide
    assert thu_nam_deck.slides[0].has_notes_slide
    thursday, sunday = slide_texts(thu_nam_deck), slide_texts(cn_deck)
    assert thursday[6].startswith("ĐÁP CA") and thursday[7].startswith("Alleluia!")
    assert sunday[1:] == [*thursday[1:7], "", *thursday[7:]]


def test_the_file_name_can_be_changed(app, admin, week_songs):
    week = generate(admin, week_songs, "CN", fileName="  CN 21/12: Lễ Giáng Sinh.pptx ").json()
    (file,) = week["generations"]
    assert file["fileName"] == "CN 21-12- Lễ Giáng Sinh.pptx"
    response = admin.get(f"/api/presentations/{week['id']}/files/{file['id']}")
    assert response.headers["content-type"] == (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    )
    assert response.headers["content-disposition"] == (
        "attachment; filename*=utf-8''CN%2021-12-%20L%E1%BB%85%20Gi%C3%A1ng%20Sinh.pptx"
    )
    assert deck(admin, week["id"], file).core_properties.title == "CN 21-12- Lễ Giáng Sinh"

    # Empty: the default name; a name Windows cannot use gets "_".
    for name, expected in (("   ", "Thứ Năm.pptx"), (".pptx", "Thứ Năm.pptx"), ("con", "con_.pptx")):
        week = generate(admin, week_songs, "THU_NAM", presentation_id=week["id"], fileName=name).json()
        assert week["generations"][0]["fileName"] == expected
    response = generate(admin, week_songs, "THU_NAM", fileName="x" * 101)
    assert error_of(response)["fieldErrors"] == {"fileName": "errors.tooLong"}


def test_an_uploaded_picture_becomes_the_background_of_the_first_slide(app, admin, week_songs):
    # A tall picture is cropped around its centre to 16:9; the slide keeps its text on top.
    picture = Image.new("RGB", (1600, 1800), "blue")
    picture.paste(Image.new("RGB", (1600, 900), "red"), (0, 450))
    buffer = io.BytesIO()
    picture.save(buffer, "PNG")
    uploaded = upload_picture(admin, buffer.getvalue())
    assert uploaded.status_code == 201, uploaded.text
    image = uploaded.json()
    assert (image["fileName"], image["width"], image["height"]) == ("bìa.png", 1600, 900)
    shown = admin.get(f"/api/presentation-images/{image['id']}")
    assert shown.status_code == 200
    assert shown.headers["content-type"] == "image/jpeg"

    week = generate(admin, week_songs, "THU_NAM", coverImageId=image["id"]).json()
    file = week["generations"][0]
    assert file["coverImageId"] == image["id"]
    prs = deck(admin, week["id"], file)
    background = background_picture(prs)
    assert background is not None and background.size == (1600, 900)
    red, green, blue = background.convert("RGB").getpixel((800, 450))
    assert red > 200 and green < 60 and blue < 60  # only the red middle is kept
    assert slide_texts(prs)[0] == "THỨ NĂM TUẦN …\nMÙA …\nNĂM …"
    assert background_picture(prs, 1) is None

    cn = generate(admin, week_songs, "CN", presentation_id=week["id"], coverImageId=image["id"]).json()
    cn_deck = deck(admin, week["id"], cn["generations"][0])
    assert background_picture(cn_deck) is not None
    assert not cn_deck.slides[0].shapes


def test_pictures_are_checked_prepared_and_limited(app, admin, week_songs):
    large = upload_picture(admin, png(4000, 2250)).json()
    assert (large["width"], large["height"]) == (2560, 1440)
    # Transparent parts take the slides' dark blue.
    clear = upload_picture(admin, png(320, 180, (0, 0, 0, 0), "RGBA")).json()
    shown = Image.open(io.BytesIO(admin.get(f"/api/presentation-images/{clear['id']}").content))
    red, green, blue = shown.getpixel((160, 90))
    assert red < 15 and green < 50 and 70 < blue < 140

    for data in (b"not a picture", b"\x89PNG\r\n\x1a\n broken", png(10, 4)):
        response = upload_picture(admin, data, "x.png")
        assert response.status_code == 415, data[:20]
        assert error_of(response) == {"message": "errors.imageType", "params": {"name": "x.png"}}

    response = generate(admin, week_songs, "THU_NAM", coverImageId=999999)
    assert error_of(response)["fieldErrors"] == {"coverImageId": "errors.coverImageGone"}


def test_unused_pictures_are_removed_after_a_day_and_with_their_week(app, admin, week_songs):
    used = upload_picture(admin, png(320, 180)).json()
    unused = upload_picture(admin, png(320, 180, "green")).json()
    week = generate(admin, week_songs, "CN", coverImageId=used["id"]).json()
    folder = app.state.settings.uploads_dir / "presentation-images"
    assert len(list(folder.glob("*.jpg"))) == 2

    with app.state.db.session() as session:
        for image in session.scalars(select(PresentationImage)):
            image.created_at = image.created_at - timedelta(days=2)
        session.commit()
        assert service.purge_stale_cover_images(session, app.state.storage) == 1
        assert list(session.scalars(select(PresentationImage.id))) == [used["id"]]
    assert admin.get(f"/api/presentation-images/{unused['id']}").status_code == 404
    assert len(list(folder.glob("*.jpg"))) == 1

    assert admin.delete(f"/api/presentations/{week['id']}").status_code == 204
    assert admin.get(f"/api/presentation-images/{used['id']}").status_code == 404
    assert list(folder.glob("*.jpg")) == []


def test_an_incomplete_week_is_not_generated_and_not_saved(app, admin, week_songs):
    with app.state.db.session() as session:
        without_lyrics = session.scalar(select(Song.id).where(Song.id.not_in(week_songs.values())).limit(1))
    response = generate(
        admin,
        {"nhapLe": week_songs["nhapLe"], "dangLe": without_lyrics, "hiepLe": None},
        "CN",
        dapCaText="   ",
        alleluiaText="",
        coverImageId=999999,
    )
    assert response.status_code == 422
    assert error_of(response) == {
        "message": "errors.presentationIncomplete",
        "fieldErrors": {
            "coverImageId": "errors.coverImageGone",
            "dangLe": "errors.songHasNoLyrics",
            "hiepLe": "errors.songRequired",
            "ketLe": "errors.songRequired",
            "dapCaText": "errors.required",
            "alleluiaText": "errors.required",
        },
    }
    with app.state.db.session() as session:
        assert session.scalar(select(func.count()).select_from(WeeklyPresentation)) == 0


def test_the_input_is_checked(admin, week_songs):
    response = generate(admin, week_songs, "OTHER", dapCaText="x" * 3001)
    assert response.status_code == 422
    assert error_of(response)["fieldErrors"] == {
        "dapCaText": "errors.tooLong",
        "presentationType": "errors.invalidInput",
    }
    body = {**week_input(week_songs)}
    assert error_of(admin.post("/api/presentations/generate", json=body))["fieldErrors"] == {
        "presentationType": "errors.invalidInput"
    }


def test_generating_the_other_deck_for_the_same_input(app, admin, week_songs):
    first = generate(admin, week_songs, "THU_NAM").json()
    second = generate(admin, week_songs, "CN", presentation_id=first["id"]).json()
    assert second["id"] == first["id"]
    assert second["revision"] == 1  # same input: the Thứ 5 file still matches it
    assert [g["presentationType"] for g in second["generations"]] == ["CN", "THU_NAM"]
    assert all(g["current"] for g in second["generations"])


def test_changing_the_input_makes_earlier_files_outdated(app, admin, week_songs):
    first = generate(admin, week_songs, "THU_NAM").json()
    generate(admin, week_songs, "CN", presentation_id=first["id"])
    changed = generate(admin, week_songs, "THU_NAM", presentation_id=first["id"], alleluiaText="Alleluia! Mới.").json()
    assert changed["revision"] == 2
    assert changed["alleluiaText"] == "Alleluia! Mới."
    newest, *older = changed["generations"]
    assert newest["current"] is True
    assert [g["current"] for g in older] == [False, False]
    # Old files can still be downloaded from the history.
    assert admin.get(f"/api/presentations/{first['id']}/files/{older[0]['id']}").status_code == 200


def test_a_failed_deck_is_recorded_and_can_be_made_again(app, admin, week_songs, monkeypatch):
    real_render = service.render_presentation

    def broken(*args, **kwargs):
        raise RuntimeError("template broken")

    monkeypatch.setattr(service, "render_presentation", broken)
    week = generate(admin, week_songs, "CN", fileName="CN Giáng Sinh").json()
    (failed,) = week["generations"]
    assert failed["status"] == "failed"
    assert failed["errorMessage"] == "errors.generationFailed"
    assert failed["sizeBytes"] is None
    assert failed["fileName"] == "CN Giáng Sinh.pptx"
    assert admin.get(f"/api/presentations/{week['id']}/files/{failed['id']}").status_code == 404

    monkeypatch.setattr(service, "render_presentation", real_render)
    retried = generate(admin, week_songs, "CN", presentation_id=week["id"], fileName="CN Giáng Sinh").json()
    assert retried["generations"][0]["status"] == "succeeded"
    assert admin.get(f"/api/presentations/{week['id']}/files/{retried['generations'][0]['id']}").status_code == 200


def test_a_storage_failure_is_reported(app, admin, week_songs, monkeypatch):
    storage = app.state.storage
    real_save = storage.save

    def failing_save(key, data, content_type):
        raise OSError("disk full")

    monkeypatch.setattr(storage, "save", failing_save)
    week = generate(admin, week_songs, "THU_NAM").json()
    assert week["generations"][0]["status"] == "failed"
    assert week["generations"][0]["errorMessage"] == "errors.fileSaveFailed"
    monkeypatch.setattr(storage, "save", real_save)


def test_history_lists_each_click_once(app, admin, week_songs):
    first = generate(admin, week_songs, "THU_NAM").json()
    generate(admin, week_songs, "CN", presentation_id=first["id"], fileName="Chúa Nhật")
    history = admin.get("/api/presentations/history").json()
    assert history["total"] == 2
    newest, oldest = history["items"]
    assert [(g["presentationType"], g["fileName"]) for g in newest["generations"]] == [("CN", "Chúa Nhật.pptx")]
    assert [g["presentationType"] for g in oldest["generations"]] == ["THU_NAM"]
    assert oldest["presentationId"] == first["id"]
    assert oldest["createdByName"] == "Anna Admin"
    assert [song["id"] for song in oldest["inputs"]["songs"]["nhapLe"]] == [week_songs["nhapLe"]]
    assert oldest["inputs"]["dapCaTitle"] == "Tv 144"

    page = admin.get("/api/presentations/history", params={"page": 2, "pageSize": 1}).json()
    assert [item["batch"] for item in page["items"]] == [oldest["batch"]]


def test_a_deleted_song_leaves_its_slot_empty_but_history_keeps_its_title(app, admin, week_songs):
    week = generate(admin, week_songs, "THU_NAM").json()
    title = week["ketLe"]["title"]
    assert admin.delete(f"/api/songs/{week_songs['ketLe']}").status_code == 204
    reloaded = admin.get(f"/api/presentations/{week['id']}").json()
    assert reloaded["ketLe"] is None
    history = admin.get("/api/presentations/history").json()
    assert history["items"][0]["inputs"]["songs"]["ketLe"][0]["title"] == title


def test_hiep_le_can_have_several_songs_sung_in_order(app, admin, week_songs, communion_songs):
    communion = [week_songs["hiepLe"], *communion_songs]
    week = generate(admin, week_songs, "THU_NAM", hiepLe=communion).json()
    assert [song["id"] for song in week["hiepLe"]] == communion
    assert more_song_rows(app) == [(week["id"], "hiep_le", 1, communion[1]), (week["id"], "hiep_le", 2, communion[2])]

    (thu_nam,) = week["generations"]
    # Two more songs of 4 slides each, each after a separator.
    assert thu_nam["slideCount"] == 1 + 4 * 4 + 1 + 1 + 4 + 2 * (4 + 1)
    texts = slide_texts(deck(admin, week["id"], thu_nam))
    headings = [text.split(" | ")[0] for text in texts if text.startswith("HIỆP LỄ: ")]
    titles = [song["title"].upper() for song in week["hiepLe"]]
    assert headings == [f"HIỆP LỄ: {title}" for title in titles]
    assert texts[texts.index(f"{headings[1]} | ĐK: Hiệp 2 điệp khúc") - 1] == ""  # the separator
    assert texts[-4].startswith("KẾT LỄ: ")  # Kết lễ still comes last

    history = admin.get("/api/presentations/history").json()
    assert [song["id"] for song in history["items"][0]["inputs"]["songs"]["hiepLe"]] == communion
    with app.state.db.session() as session:
        summary = session.scalar(select(AuditLog.summary).where(AuditLog.action == "presentation.generated"))
    assert [song["title"] for song in week["hiepLe"]] == summary.split(" · ")[2:5]


def test_only_a_change_of_the_hiep_le_songs_is_a_new_revision(app, admin, week_songs, communion_songs):
    first, second = week_songs["hiepLe"], communion_songs[0]
    week = generate(admin, week_songs, "THU_NAM", hiepLe=[first, second]).json()
    same = generate(admin, week_songs, "CN", presentation_id=week["id"], hiepLe=[first, second]).json()
    assert same["revision"] == 1

    swapped = generate(admin, week_songs, "THU_NAM", presentation_id=week["id"], hiepLe=[second, first]).json()
    assert swapped["revision"] == 2
    assert [song["id"] for song in swapped["hiepLe"]] == [second, first]
    assert [g["current"] for g in swapped["generations"]] == [True, False, False]

    third = communion_songs[1]
    replaced = generate(admin, week_songs, "THU_NAM", presentation_id=week["id"], hiepLe=[second, third]).json()
    assert replaced["revision"] == 3
    assert more_song_rows(app) == [(week["id"], "hiep_le", 1, third)]

    one = generate(admin, week_songs, "THU_NAM", presentation_id=week["id"], hiepLe=[second]).json()
    assert one["revision"] == 4
    assert [song["id"] for song in one["hiepLe"]] == [second]
    assert more_song_rows(app) == []


def test_each_hiep_le_song_is_checked_on_its_own(app, admin, week_songs, communion_songs):
    with app.state.db.session() as session:
        without_lyrics = session.scalar(
            select(Song.id).where(Song.id.not_in([*week_songs.values(), *communion_songs])).limit(1)
        )
    response = generate(admin, week_songs, "THU_NAM", hiepLe=[communion_songs[0], None, without_lyrics])
    assert response.status_code == 422
    assert error_of(response)["fieldErrors"] == {
        "hiepLe.1": "errors.songRequired",
        "hiepLe.2": "errors.songHasNoLyrics",
    }
    assert error_of(generate(admin, week_songs, "THU_NAM", hiepLe=[]))["fieldErrors"] == {
        "hiepLe": "errors.songRequired"
    }
    assert error_of(generate(admin, week_songs, "THU_NAM", hiepLe=[None, communion_songs[0]]))["fieldErrors"] == {
        "hiepLe": "errors.songRequired"
    }
    with app.state.db.session() as session:
        assert session.scalar(select(func.count()).select_from(WeeklyPresentation)) == 0


def test_hiep_le_songs_are_limited_and_one_id_is_still_accepted(app, admin, week_songs, communion_songs):
    too_many = [week_songs["hiepLe"], *communion_songs] * 2
    response = generate(admin, week_songs, "THU_NAM", hiepLe=too_many)
    assert response.status_code == 422
    assert error_of(response)["fieldErrors"] == {"hiepLe": "errors.invalidInput"}
    assert generate(admin, week_songs, "THU_NAM", hiepLe=["x"]).status_code == 422

    # The form as it was before several songs: one id.
    week = generate(admin, week_songs, "THU_NAM", hiepLe=communion_songs[0]).json()
    assert [song["id"] for song in week["hiepLe"]] == [communion_songs[0]]


def test_a_deleted_hiep_le_song_leaves_the_list(app, admin, week_songs, communion_songs):
    communion = [week_songs["hiepLe"], *communion_songs]
    week = generate(admin, week_songs, "THU_NAM", hiepLe=communion).json()
    assert admin.delete(f"/api/songs/{communion[1]}").status_code == 204
    reloaded = admin.get(f"/api/presentations/{week['id']}").json()
    assert [song["id"] for song in reloaded["hiepLe"]] == [communion[0], communion[2]]
    assert admin.delete(f"/api/songs/{communion[0]}").status_code == 204
    reloaded = admin.get(f"/api/presentations/{week['id']}").json()
    assert [song["id"] for song in reloaded["hiepLe"]] == [communion[2]]
    history = admin.get("/api/presentations/history").json()
    assert [song["id"] for song in history["items"][0]["inputs"]["songs"]["hiepLe"]] == communion


def test_deleting_a_week_removes_its_files(app, admin, week_songs, communion_songs):
    week = generate(admin, week_songs, "THU_NAM", hiepLe=[week_songs["hiepLe"], *communion_songs]).json()
    assert len(more_song_rows(app)) == 2
    generate(admin, week_songs, "CN", presentation_id=week["id"], hiepLe=[week_songs["hiepLe"], *communion_songs])
    files = list((app.state.settings.uploads_dir / "presentations").glob("*.pptx"))
    assert len(files) == 2
    assert admin.delete(f"/api/presentations/{week['id']}").status_code == 204
    assert not any(path.exists() for path in files)
    assert admin.get(f"/api/presentations/{week['id']}").status_code == 404
    assert admin.get("/api/presentations/history").json()["total"] == 0
    assert more_song_rows(app) == []
    with app.state.db.session() as session:
        assert list(session.scalars(select(AuditLog.action).where(AuditLog.entity_type == "presentation"))) == [
            "presentation.generated",
            "presentation.generated",
            "presentation.deleted",
        ]


def test_an_incomplete_week_can_be_saved_as_a_draft(app, admin, week_songs, communion_songs):
    picture = upload_picture(admin, png(320, 180)).json()
    response = save_draft(
        admin,
        {"nhapLe": week_songs["nhapLe"], "hiepLe": [None, communion_songs[0], None], "dapCaText": " Đáp ca\n  dở "},
        "CN",
        fileName="CN Lễ Lá",
        coverImageId=picture["id"],
    )
    assert response.status_code == 200, response.text
    week = response.json()
    assert week["revision"] == 1
    assert week["nhapLe"]["id"] == week_songs["nhapLe"]
    assert week["dangLe"] is None and week["ketLe"] is None
    # The songs chosen stay in order; empty places are not kept.
    assert [song["id"] for song in week["hiepLe"]] == [communion_songs[0]]
    assert (week["dapCaText"], week["alleluiaText"], week["dapCaTitle"]) == ("Đáp ca\ndở", "", "")
    assert (week["presentationType"], week["fileName"], week["coverImageId"]) == ("CN", "CN Lễ Lá", picture["id"])
    assert week["generations"] == []
    assert admin.get(f"/api/presentations/{week['id']}").json() == week
    assert admin.get("/api/presentations/history").json()["total"] == 0

    drafts = admin.get("/api/presentations/drafts").json()
    assert drafts == {
        "items": [
            {
                "id": week["id"],
                "updatedAt": week["updatedAt"],
                "updatedByName": week["updatedByName"],
                "presentationType": "CN",
                "fileName": "CN Lễ Lá",
                "weekNumber": None,
                "liturgicalYear": None,
                "season": None,
                "songs": [song_title(app, week_songs["nhapLe"]), song_title(app, communion_songs[0])],
                "hasFiles": False,
            }
        ],
        "total": 1,
    }
    assert audit_actions(app) == ["presentation.saved"]

    # The week is checked when a deck is made from it, then it is no longer a draft.
    incomplete = generate(admin, week_songs, "CN", presentation_id=week["id"], alleluiaText="")
    assert error_of(incomplete)["fieldErrors"] == {"alleluiaText": "errors.required"}
    made = generate(admin, week_songs, "CN", presentation_id=week["id"], fileName="CN Lễ Lá").json()
    assert made["id"] == week["id"]
    assert made["revision"] == 2
    assert made["generations"][0]["fileName"] == "CN Lễ Lá.pptx"
    assert admin.get("/api/presentations/drafts").json() == {"items": [], "total": 0}
    assert audit_actions(app) == ["presentation.saved", "presentation.generated"]


def test_a_draft_changes_the_revision_only_when_the_input_changes(app, admin, week_songs):
    week = generate(admin, week_songs, "THU_NAM").json()
    assert (week["presentationType"], week["fileName"], week["coverImageId"]) == ("THU_NAM", None, None)

    # Another day and name only: the Thứ 5 file still matches the input.
    other_deck = save_draft(admin, week_input(week_songs), "CN", week["id"], fileName="CN").json()
    assert other_deck["revision"] == 1
    assert (other_deck["presentationType"], other_deck["fileName"]) == ("CN", "CN")
    assert other_deck["generations"][0]["current"] is True
    assert other_deck["updatedAt"] >= week["updatedAt"]
    assert admin.get("/api/presentations/drafts").json()["total"] == 0

    # Nothing new: nothing is written.
    same = save_draft(admin, week_input(week_songs), "CN", week["id"], fileName="CN").json()
    assert same["updatedAt"] == other_deck["updatedAt"]

    changed = save_draft(admin, week_input(week_songs, alleluiaText="Alleluia! Mới."), "CN", week["id"]).json()
    assert changed["revision"] == 2
    assert changed["alleluiaText"] == "Alleluia! Mới."
    assert changed["fileName"] is None
    assert changed["generations"][0]["current"] is False
    (draft,) = admin.get("/api/presentations/drafts").json()["items"]
    assert (draft["id"], draft["hasFiles"]) == (week["id"], True)
    assert audit_actions(app) == ["presentation.generated", "presentation.saved"]


def test_drafts_are_listed_most_recent_first(app, admin, week_songs, monkeypatch):
    first = save_draft(admin, {"nhapLe": week_songs["nhapLe"]}).json()
    second = save_draft(admin, {"dapCaText": "Chỉ có Đáp ca"}).json()
    drafts = admin.get("/api/presentations/drafts").json()
    assert [item["id"] for item in drafts["items"]] == [second["id"], first["id"]]
    assert drafts["items"][0]["songs"] == []
    save_draft(admin, {"nhapLe": week_songs["nhapLe"], "ketLe": week_songs["ketLe"]}, presentation_id=first["id"])
    monkeypatch.setattr(service, "MAX_DRAFTS_LISTED", 1)
    drafts = admin.get("/api/presentations/drafts").json()
    assert [item["id"] for item in drafts["items"]] == [first["id"]]
    assert drafts["total"] == 2


def test_a_draft_is_checked_and_unknown_songs_are_left_out(app, admin, week_songs):
    response = save_draft(admin, {"dapCaText": "x" * 3001}, "OTHER", fileName="a" * 101)
    assert response.status_code == 422
    assert error_of(response)["fieldErrors"] == {
        "dapCaText": "errors.tooLong",
        "presentationType": "errors.invalidInput",
        "fileName": "errors.tooLong",
    }
    gone = save_draft(admin, {"nhapLe": week_songs["nhapLe"]}, coverImageId=999999)
    assert gone.status_code == 422
    assert error_of(gone) == {
        "message": "errors.coverImageGone",
        "fieldErrors": {"coverImageId": "errors.coverImageGone"},
    }
    assert save_draft(admin, {"nhapLe": week_songs["nhapLe"]}, presentation_id=999999).status_code == 404
    with app.state.db.session() as session:
        assert session.scalar(select(func.count()).select_from(WeeklyPresentation)) == 0

    week = save_draft(admin, {"nhapLe": 999999, "hiepLe": [999998, week_songs["hiepLe"]]}).json()
    assert week["nhapLe"] is None
    assert [song["id"] for song in week["hiepLe"]] == [week_songs["hiepLe"]]


def test_a_picture_kept_by_a_draft_is_not_removed(app, admin, week_songs):
    kept = upload_picture(admin, png(320, 180)).json()
    replaced = upload_picture(admin, png(320, 180, "green")).json()
    week = save_draft(admin, {"nhapLe": week_songs["nhapLe"]}, coverImageId=replaced["id"]).json()
    save_draft(admin, {"nhapLe": week_songs["nhapLe"]}, presentation_id=week["id"], coverImageId=kept["id"])
    with app.state.db.session() as session:
        for image in session.scalars(select(PresentationImage)):
            image.created_at = image.created_at - timedelta(days=2)
        session.commit()
        assert service.purge_stale_cover_images(session, app.state.storage) == 1
        assert list(session.scalars(select(PresentationImage.id))) == [kept["id"]]
    assert admin.delete(f"/api/presentations/{week['id']}").status_code == 204
    assert admin.get(f"/api/presentation-images/{kept['id']}").status_code == 404
    assert list((app.state.settings.uploads_dir / "presentation-images").glob("*.jpg")) == []


def test_only_admins_can_use_presentations(app, admin, member, anonymous, week_songs):
    image = upload_picture(admin, png(320, 180)).json()
    week = generate(admin, week_songs, "THU_NAM", coverImageId=image["id"]).json()
    file_id = week["generations"][0]["id"]
    for client, status in ((member, 403), (anonymous, 401)):
        attempts = [
            generate(client, week_songs, "THU_NAM"),
            save_draft(client, week_input(week_songs)),
            client.get("/api/presentations/drafts"),
            upload_picture(client, png(320, 180)),
            client.get(f"/api/presentation-images/{image['id']}"),
            client.get("/api/presentations/history"),
            client.get(f"/api/presentations/{week['id']}"),
            client.get(f"/api/presentations/{week['id']}/files/{file_id}"),
            client.delete(f"/api/presentations/{week['id']}"),
        ]
        assert [response.status_code for response in attempts] == [status] * len(attempts)


def test_unknown_weeks_and_files_are_not_found(admin, week_songs):
    week = generate(admin, week_songs, "THU_NAM").json()
    assert admin.get("/api/presentations/999999").status_code == 404
    assert admin.get(f"/api/presentations/{week['id']}/files/999999").status_code == 404
    assert generate(admin, week_songs, "CN", presentation_id=999999).status_code == 404


def test_a_replacement_logo_in_the_data_folder_is_used(app, admin, week_songs, tmp_path):
    folder = app.state.settings.data_dir / "presentation"
    folder.mkdir(exist_ok=True)
    logo = folder / "separator.png"
    Image.new("RGB", (160, 90), "red").save(logo)
    try:
        week = generate(admin, week_songs, "THU_NAM").json()
        prs = deck(admin, week["id"], week["generations"][0])
        pictures = [shape for slide in prs.slides for shape in slide.shapes if shape.shape_type == 13]
        assert pictures
        assert pictures[0].image.size == (160, 90)
    finally:
        logo.unlink()


# --- A song's order this week ("Thứ tự hát") ------------------------------------------------


def four_verses(name: str) -> dict:
    """A song of four verses and a chorus, sung 1, ĐK, 2, ĐK, 3, ĐK, 4, ĐK by default."""
    verses = [{"id": f"verse_{n}", "label": str(n), "slides": [f"{name} lời {n}"]} for n in range(1, 5)]
    return {
        "lyrics": {"verses": verses, "chorus": {"id": "chorus", "label": "ĐK", "slides": [f"{name} điệp khúc"]}},
        "presentationSequence": [item for n in range(1, 5) for item in (f"verse_{n}", "chorus")],
    }


def section_slides(texts: list[str], heading: str) -> list[str]:
    """The lyrics of one song in the deck: from its heading slide to the next separator."""
    start = next(index for index, text in enumerate(texts) if text.startswith(heading))
    end = texts.index("", start)
    return [texts[start].split(" | ", 1)[1], *texts[start + 1 : end]]


@pytest.fixture
def offertory(admin, week_songs) -> int:
    song = week_songs["dangLe"]
    assert admin.put(f"/api/songs/{song}/lyrics", json=four_verses("Dâng")).status_code == 200
    return song


def test_a_song_can_be_sung_in_an_order_of_its_own_this_week(app, admin, week_songs, offertory):
    order = ["verse_1", "verse_2", "chorus", "verse_3", "chorus"]
    response = generate(admin, week_songs, "THU_NAM", sequences={"dangLe": [order]})
    assert response.status_code == 200, response.text
    week = response.json()
    assert week["sequences"] == {"nhapLe": [None], "dangLe": [order], "hiepLe": [None], "ketLe": [None]}

    texts = slide_texts(deck(admin, week["id"], week["generations"][0]))
    assert section_slides(texts, "DÂNG LỄ: ") == [
        "1. Dâng lời 1",
        "2. Dâng lời 2",
        "ĐK: Dâng điệp khúc",
        "3. Dâng lời 3",
        "ĐK: Dâng điệp khúc",
    ]
    # The other songs follow their own order.
    assert section_slides(texts, "NHẬP LỄ: ")[0] == "ĐK: Bài 1 điệp khúc"
    # The song itself is not changed, and the history keeps the order used.
    assert (
        admin.get(f"/api/songs/{offertory}").json()["presentationSequence"] == four_verses("x")["presentationSequence"]
    )
    history = admin.get("/api/presentations/history").json()["items"][0]["inputs"]["songs"]
    assert history["dangLe"][0]["sequence"] == order
    assert "sequence" not in history["nhapLe"][0]
    assert admin.get(f"/api/presentations/{week['id']}").json()["sequences"]["dangLe"] == [order]


def test_the_song_s_own_order_and_verses_it_does_not_have_are_not_kept(app, admin, week_songs, offertory):
    own = four_verses("x")["presentationSequence"]
    week = generate(admin, week_songs, "THU_NAM", sequences={"dangLe": [own], "nhapLe": None}).json()
    assert week["sequences"]["dangLe"] == [None]
    with app.state.db.session() as session:
        assert session.get(WeeklyPresentation, week["id"]).song_sequences is None

    again = generate(
        admin,
        week_songs,
        "THU_NAM",
        presentation_id=week["id"],
        sequences={"dangLe": [["verse_9", "verse_4", "chorus"]]},
    ).json()
    assert again["revision"] == 2
    assert again["sequences"]["dangLe"] == [["verse_4", "chorus"]]
    with app.state.db.session() as session:
        stored = session.get(WeeklyPresentation, week["id"]).song_sequences
    assert stored == {"dang_le": {str(offertory): ["verse_4", "chorus"]}}

    # The same order again is no new revision; going back to the song's own order is one.
    same = generate(
        admin, week_songs, "CN", presentation_id=week["id"], sequences={"dangLe": [["verse_4", "chorus"]]}
    ).json()
    assert same["revision"] == 2
    back = generate(admin, week_songs, "CN", presentation_id=week["id"]).json()
    assert (back["revision"], back["sequences"]["dangLe"]) == (3, [None])


def test_an_order_follows_its_song_when_songs_are_moved(app, admin, week_songs, communion_songs):
    first, second = week_songs["hiepLe"], communion_songs[0]
    week = generate(admin, week_songs, "THU_NAM", hiepLe=[first, second], sequences={"hiepLe": [None, ["chorus"]]})
    assert week.json()["sequences"]["hiepLe"] == [None, ["chorus"]]
    swapped = generate(
        admin,
        week_songs,
        "THU_NAM",
        presentation_id=week.json()["id"],
        hiepLe=[second, first],
        sequences={"hiepLe": [["chorus"], None]},
    ).json()
    assert swapped["sequences"]["hiepLe"] == [["chorus"], None]
    texts = slide_texts(deck(admin, swapped["id"], swapped["generations"][0]))
    assert section_slides(texts, f"HIỆP LỄ: {song_title(app, second).upper()}") == ["ĐK: Hiệp 2 điệp khúc"]


def test_an_order_of_its_own_is_checked(app, admin, week_songs, offertory):
    empty = generate(admin, week_songs, "THU_NAM", sequences={"dangLe": [[]]})
    assert error_of(empty)["fieldErrors"] == {"dangLe": "errors.sequenceEmpty"}
    gone = generate(admin, week_songs, "THU_NAM", sequences={"dangLe": [["verse_9"]]})
    assert error_of(gone)["fieldErrors"] == {"dangLe": "errors.sequenceEmpty"}
    too_many = generate(admin, week_songs, "THU_NAM", sequences={"dangLe": [["verse_1"] * 61]})
    assert error_of(too_many)["fieldErrors"] == {"sequences": "errors.invalidInput"}
    for wrong in ("verse_1", {"dangLe": "verse_1"}, {"dangLe": [[1]]}, {"dangLe": [[" "]]}):
        response = generate(admin, week_songs, "THU_NAM", sequences=wrong)
        assert error_of(response)["fieldErrors"] == {"sequences": "errors.invalidInput"}, wrong
    with app.state.db.session() as session:
        assert session.scalar(select(func.count()).select_from(WeeklyPresentation)) == 0


def test_a_draft_keeps_the_order_chosen(app, admin, week_songs, offertory):
    with app.state.db.session() as session:
        without_lyrics = session.scalar(select(Song.id).where(Song.id.not_in(week_songs.values())).limit(1))
    values = {"dangLe": offertory, "ketLe": without_lyrics, "sequences": {"dangLe": [[]], "ketLe": [["chorus"]]}}
    week = save_draft(admin, values).json()
    # An emptied order is kept as it is (checked when a deck is made); a song without lyrics has none.
    assert week["sequences"] == {"nhapLe": [], "dangLe": [[]], "hiepLe": [], "ketLe": [None]}
    again = save_draft(admin, values, presentation_id=week["id"]).json()
    assert again["revision"] == 1


def test_only_the_alleluia_verse_needs_to_be_typed(app, admin, week_songs):
    week = generate(admin, week_songs, "THU_NAM", alleluiaText="Chúa phán: “Nếu ai yêu mến Thầy”.").json()
    (file,) = week["generations"]
    texts = slide_texts(deck(admin, week["id"], file))
    assert texts[7] == "Alleluia! Alleluia! Chúa phán: “Nếu ai yêu mến Thầy”. Alleluia!"
    # The week keeps what was typed.
    assert week["alleluiaText"] == "Chúa phán: “Nếu ai yêu mến Thầy”."
    assert file["templateVersion"] == "THU_NAM_v4"


# --- The week of the liturgical year: file name and Thursday title ------------------------------


def test_the_week_makes_the_file_name_and_the_thursday_title(app, admin, week_songs):
    week = generate(admin, week_songs, "THU_NAM", weekNumber="1", liturgicalYear="b", season="mv").json()
    assert (week["weekNumber"], week["liturgicalYear"], week["season"]) == (1, "B", "MV")
    (thursday,) = week["generations"]
    assert thursday["fileName"] == "Thứ Năm 1B MV.pptx"
    prs = deck(admin, week["id"], thursday)
    assert slide_texts(prs)[0] == "THỨ NĂM TUẦN I\nMÙA VỌNG\nNĂM B"
    # Nothing left to type: no reminder in the notes.
    assert not prs.slides[0].has_notes_slide
    assert prs.core_properties.title == "Thứ Năm 1B MV"

    # The same week for Sunday; the week is a deck setting, not a new revision.
    sunday = generate(
        admin, week_songs, "CN", presentation_id=week["id"], weekNumber=1, liturgicalYear="B", season="MV"
    )
    assert sunday.json()["generations"][0]["fileName"] == "CN 1B MV.pptx"
    assert sunday.json()["revision"] == 1
    history = admin.get("/api/presentations/history").json()["items"][0]["inputs"]
    assert history["week"] == "1B MV"

    # Some parts only: left out of the name, "…" on the slide, with the reminder.
    partial = generate(admin, week_songs, "THU_NAM", presentation_id=week["id"], weekNumber=28, season="TN").json()
    assert partial["revision"] == 1
    assert (partial["weekNumber"], partial["liturgicalYear"], partial["season"]) == (28, None, "TN")
    assert partial["generations"][0]["fileName"] == "Thứ Năm 28 TN.pptx"
    prs = deck(admin, week["id"], partial["generations"][0])
    assert slide_texts(prs)[0] == "THỨ NĂM TUẦN XXVIII\nMÙA THƯỜNG NIÊN\nNĂM …"
    assert prs.slides[0].has_notes_slide

    # A name typed is kept as it is.
    named = generate(admin, week_songs, "CN", presentation_id=week["id"], weekNumber=4, fileName="CN Lễ Lá").json()
    assert named["generations"][0]["fileName"] == "CN Lễ Lá.pptx"


def test_the_week_is_checked_and_kept_by_a_draft(app, admin, week_songs):
    for value in (0, 35, "x", 1.5):
        response = generate(admin, week_songs, "THU_NAM", weekNumber=value)
        assert error_of(response)["fieldErrors"] == {"weekNumber": "errors.weekNumber"}, value
    response = generate(admin, week_songs, "THU_NAM", liturgicalYear="D", season="XX")
    assert error_of(response)["fieldErrors"] == {
        "liturgicalYear": "errors.invalidInput",
        "season": "errors.invalidInput",
    }

    draft = save_draft(admin, {"weekNumber": 2, "liturgicalYear": "C", "season": "GS"}, "CN").json()
    assert (draft["weekNumber"], draft["liturgicalYear"], draft["season"]) == (2, "C", "GS")
    (listed,) = admin.get("/api/presentations/drafts").json()["items"]
    assert (listed["weekNumber"], listed["liturgicalYear"], listed["season"]) == (2, "C", "GS")
    cleared = save_draft(admin, {"weekNumber": "", "season": ""}, "CN", presentation_id=draft["id"]).json()
    assert (cleared["weekNumber"], cleared["liturgicalYear"], cleared["season"]) == (None, None, None)

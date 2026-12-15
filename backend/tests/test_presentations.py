"""Weekly PowerPoint decks: the form's input, generation, partial failure, history, downloads."""

from __future__ import annotations

import io
import zipfile

import pytest
from pptx import Presentation
from sqlalchemy import func, select

from thanhca.models import AuditLog, Song, WeeklyPresentation, WeeklyPresentationSong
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


def generate(client, songs, types, presentation_id=None, **overrides):
    body = {**week_input(songs, **overrides), "types": types}
    if presentation_id is not None:
        body["presentationId"] = presentation_id
    return client.post("/api/presentations/generate", json=body)


def deck(client, presentation_id: int, generation: dict) -> Presentation:
    response = client.get(f"/api/presentations/{presentation_id}/files/{generation['id']}")
    assert response.status_code == 200
    return Presentation(io.BytesIO(response.content))


def slide_texts(prs: Presentation) -> list[str]:
    return [" | ".join(shape.text_frame.text for shape in slide.shapes if shape.has_text_frame) for slide in prs.slides]


def test_generating_both_decks_from_one_input(app, admin, week_songs):
    response = generate(admin, week_songs, ["CN", "THU_NAM"])
    assert response.status_code == 200, response.text
    week = response.json()
    assert week["revision"] == 1
    assert week["nhapLe"]["id"] == week_songs["nhapLe"]
    assert week["nhapLe"]["hasLyrics"] is True
    assert [song["id"] for song in week["hiepLe"]] == [week_songs["hiepLe"]]
    assert week["dapCaTitle"] == "Tv 144"

    # Newest first: CN was generated after THỨ NĂM, in one batch.
    cn, thu_nam = week["generations"]
    assert (thu_nam["presentationType"], cn["presentationType"]) == ("THU_NAM", "CN")
    assert thu_nam["batch"] == cn["batch"]
    assert [thu_nam["status"], cn["status"]] == ["succeeded", "succeeded"]
    assert (thu_nam["fileName"], cn["fileName"]) == ("THỨ NĂM.pptx", "CN.pptx")
    assert (thu_nam["templateVersion"], cn["templateVersion"]) == ("THU_NAM_v1", "CN_v1")
    assert thu_nam["current"] and cn["current"]

    # cover, 3 slides per song x 4 songs (ĐK, 1, 1 tiếp, ĐK), Đáp ca, Alleluia, separators.
    assert thu_nam["slideCount"] == 1 + 4 * 4 + 1 + 1 + 4
    assert cn["slideCount"] == thu_nam["slideCount"] + 1  # CN also separates Đáp ca from Alleluia

    texts = slide_texts(deck(admin, week["id"], thu_nam))
    assert texts[1].startswith("NHẬP LỄ: ")
    assert texts[1].endswith("ĐK: Bài 1 điệp khúc")
    assert texts[2:5] == ["1. Bài 1 lời một", "1. Bài 1 lời một tiếp", "ĐK: Bài 1 điệp khúc"]
    assert texts[5] == ""  # the separator picture
    assert texts[6] == "ĐÁP CA: TV 144 | Chúa nhân ái và từ bi,\nchậm bất bình và giàu ân sủng."
    assert texts[7] == "Alleluia! Alleluia! Lời tung hô Tin Mừng. Alleluia!"


def test_downloads_have_the_exact_file_names(app, admin, week_songs):
    week = generate(admin, week_songs, ["THU_NAM", "CN"]).json()
    cn, thu_nam = week["generations"]
    response = admin.get(f"/api/presentations/{week['id']}/files/{thu_nam['id']}")
    assert response.headers["content-type"] == (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    )
    assert response.headers["content-disposition"] == "attachment; filename*=utf-8''TH%E1%BB%A8%20N%C4%82M.pptx"

    both = admin.get(f"/api/presentations/{week['id']}/download")
    assert both.status_code == 200
    assert both.headers["content-type"] == "application/zip"
    assert "filename*=UTF-8''TH%E1%BB%A8%20N%C4%82M%20%2B%20CN.zip" in both.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(both.content)) as archive:
        assert sorted(archive.namelist()) == ["CN.pptx", "THỨ NĂM.pptx"]
        assert len(Presentation(io.BytesIO(archive.read("CN.pptx"))).slides) == cn["slideCount"]


def test_an_incomplete_week_is_not_generated_and_not_saved(app, admin, week_songs):
    with app.state.db.session() as session:
        without_lyrics = session.scalar(select(Song.id).where(Song.id.not_in(week_songs.values())).limit(1))
    response = generate(
        admin,
        {"nhapLe": week_songs["nhapLe"], "dangLe": without_lyrics, "hiepLe": None},
        ["THU_NAM", "CN"],
        dapCaText="   ",
        alleluiaText="",
    )
    assert response.status_code == 422
    assert error_of(response) == {
        "message": "errors.presentationIncomplete",
        "fieldErrors": {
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
    response = generate(admin, week_songs, [], dapCaText="x" * 3001)
    assert response.status_code == 422
    assert error_of(response)["fieldErrors"] == {"dapCaText": "errors.tooLong", "types": "errors.invalidInput"}
    assert generate(admin, week_songs, ["THU_NAM", "OTHER"]).status_code == 422


def test_generating_one_deck_then_the_other_for_the_same_input(app, admin, week_songs):
    first = generate(admin, week_songs, ["THU_NAM"]).json()
    assert [g["presentationType"] for g in first["generations"]] == ["THU_NAM"]
    assert admin.get(f"/api/presentations/{first['id']}/download").status_code == 404

    second = generate(admin, week_songs, ["CN"], presentation_id=first["id"]).json()
    assert second["id"] == first["id"]
    assert second["revision"] == 1  # same input: the THỨ NĂM file still matches it
    assert [g["presentationType"] for g in second["generations"]] == ["CN", "THU_NAM"]
    assert all(g["current"] for g in second["generations"])
    assert admin.get(f"/api/presentations/{first['id']}/download").status_code == 200


def test_changing_the_input_makes_earlier_files_outdated(app, admin, week_songs):
    first = generate(admin, week_songs, ["THU_NAM", "CN"]).json()
    changed = generate(
        admin, week_songs, ["THU_NAM"], presentation_id=first["id"], alleluiaText="Alleluia! Mới."
    ).json()
    assert changed["revision"] == 2
    assert changed["alleluiaText"] == "Alleluia! Mới."
    newest, *older = changed["generations"]
    assert newest["current"] is True
    assert [g["current"] for g in older] == [False, False]
    # CN has not been generated for the new input yet.
    assert admin.get(f"/api/presentations/{first['id']}/download").status_code == 404
    # Old files can still be downloaded from the history.
    assert admin.get(f"/api/presentations/{first['id']}/files/{older[0]['id']}").status_code == 200


def test_one_deck_failing_keeps_the_other_and_can_be_retried(app, admin, week_songs, monkeypatch):
    real_render = service.render_presentation

    def failing_cn(content, template, asset):
        if template.id == "CN":
            raise RuntimeError("template broken")
        return real_render(content, template, asset)

    monkeypatch.setattr(service, "render_presentation", failing_cn)
    week = generate(admin, week_songs, ["THU_NAM", "CN"]).json()
    cn, thu_nam = week["generations"]
    assert thu_nam["status"] == "succeeded"
    assert cn["status"] == "failed"
    assert cn["errorMessage"] == "errors.generationFailed"
    assert cn["sizeBytes"] is None
    assert admin.get(f"/api/presentations/{week['id']}/files/{thu_nam['id']}").status_code == 200
    assert admin.get(f"/api/presentations/{week['id']}/files/{cn['id']}").status_code == 404

    monkeypatch.setattr(service, "render_presentation", real_render)
    retried = generate(admin, week_songs, ["CN"], presentation_id=week["id"]).json()
    assert retried["generations"][0]["presentationType"] == "CN"
    assert retried["generations"][0]["status"] == "succeeded"
    assert admin.get(f"/api/presentations/{week['id']}/download").status_code == 200


def test_a_storage_failure_is_reported_per_deck(app, admin, week_songs, monkeypatch):
    storage = app.state.storage
    real_save = storage.save

    def failing_save(key, data, content_type):
        raise OSError("disk full")

    monkeypatch.setattr(storage, "save", failing_save)
    week = generate(admin, week_songs, ["THU_NAM"]).json()
    assert week["generations"][0]["status"] == "failed"
    assert week["generations"][0]["errorMessage"] == "errors.fileSaveFailed"
    monkeypatch.setattr(storage, "save", real_save)


def test_history_lists_each_click_once(app, admin, week_songs):
    first = generate(admin, week_songs, ["THU_NAM", "CN"]).json()
    generate(admin, week_songs, ["CN"], presentation_id=first["id"])
    history = admin.get("/api/presentations/history").json()
    assert history["total"] == 2
    newest, oldest = history["items"]
    assert [g["presentationType"] for g in newest["generations"]] == ["CN"]
    assert [g["presentationType"] for g in oldest["generations"]] == ["THU_NAM", "CN"]
    assert oldest["presentationId"] == first["id"]
    assert oldest["createdByName"] == "Anna Admin"
    assert [song["id"] for song in oldest["inputs"]["songs"]["nhapLe"]] == [week_songs["nhapLe"]]
    assert oldest["inputs"]["dapCaTitle"] == "Tv 144"

    page = admin.get("/api/presentations/history", params={"page": 2, "pageSize": 1}).json()
    assert [item["batch"] for item in page["items"]] == [oldest["batch"]]


def test_a_deleted_song_leaves_its_slot_empty_but_history_keeps_its_title(app, admin, week_songs):
    week = generate(admin, week_songs, ["THU_NAM"]).json()
    title = week["ketLe"]["title"]
    assert admin.delete(f"/api/songs/{week_songs['ketLe']}").status_code == 204
    reloaded = admin.get(f"/api/presentations/{week['id']}").json()
    assert reloaded["ketLe"] is None
    history = admin.get("/api/presentations/history").json()
    assert history["items"][0]["inputs"]["songs"]["ketLe"][0]["title"] == title


def test_hiep_le_can_have_several_songs_sung_in_order(app, admin, week_songs, communion_songs):
    communion = [week_songs["hiepLe"], *communion_songs]
    week = generate(admin, week_songs, ["THU_NAM", "CN"], hiepLe=communion).json()
    assert [song["id"] for song in week["hiepLe"]] == communion
    assert more_song_rows(app) == [(week["id"], "hiep_le", 1, communion[1]), (week["id"], "hiep_le", 2, communion[2])]

    cn, thu_nam = week["generations"]
    # Two more songs of 4 slides each, each after a separator.
    assert thu_nam["slideCount"] == 1 + 4 * 4 + 1 + 1 + 4 + 2 * (4 + 1)
    assert cn["slideCount"] == thu_nam["slideCount"] + 1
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
    week = generate(admin, week_songs, ["THU_NAM"], hiepLe=[first, second]).json()
    same = generate(admin, week_songs, ["CN"], presentation_id=week["id"], hiepLe=[first, second]).json()
    assert same["revision"] == 1

    swapped = generate(admin, week_songs, ["THU_NAM"], presentation_id=week["id"], hiepLe=[second, first]).json()
    assert swapped["revision"] == 2
    assert [song["id"] for song in swapped["hiepLe"]] == [second, first]
    assert [g["current"] for g in swapped["generations"]] == [True, False, False]

    third = communion_songs[1]
    replaced = generate(admin, week_songs, ["THU_NAM"], presentation_id=week["id"], hiepLe=[second, third]).json()
    assert replaced["revision"] == 3
    assert more_song_rows(app) == [(week["id"], "hiep_le", 1, third)]

    one = generate(admin, week_songs, ["THU_NAM"], presentation_id=week["id"], hiepLe=[second]).json()
    assert one["revision"] == 4
    assert [song["id"] for song in one["hiepLe"]] == [second]
    assert more_song_rows(app) == []


def test_each_hiep_le_song_is_checked_on_its_own(app, admin, week_songs, communion_songs):
    with app.state.db.session() as session:
        without_lyrics = session.scalar(
            select(Song.id).where(Song.id.not_in([*week_songs.values(), *communion_songs])).limit(1)
        )
    response = generate(admin, week_songs, ["THU_NAM"], hiepLe=[communion_songs[0], None, without_lyrics])
    assert response.status_code == 422
    assert error_of(response)["fieldErrors"] == {
        "hiepLe.1": "errors.songRequired",
        "hiepLe.2": "errors.songHasNoLyrics",
    }
    assert error_of(generate(admin, week_songs, ["THU_NAM"], hiepLe=[]))["fieldErrors"] == {
        "hiepLe": "errors.songRequired"
    }
    assert error_of(generate(admin, week_songs, ["THU_NAM"], hiepLe=[None, communion_songs[0]]))["fieldErrors"] == {
        "hiepLe": "errors.songRequired"
    }
    with app.state.db.session() as session:
        assert session.scalar(select(func.count()).select_from(WeeklyPresentation)) == 0


def test_hiep_le_songs_are_limited_and_one_id_is_still_accepted(app, admin, week_songs, communion_songs):
    too_many = [week_songs["hiepLe"], *communion_songs] * 2
    response = generate(admin, week_songs, ["THU_NAM"], hiepLe=too_many)
    assert response.status_code == 422
    assert error_of(response)["fieldErrors"] == {"hiepLe": "errors.invalidInput"}
    assert generate(admin, week_songs, ["THU_NAM"], hiepLe=["x"]).status_code == 422

    # The form as it was before several songs: one id.
    week = generate(admin, week_songs, ["THU_NAM"], hiepLe=communion_songs[0]).json()
    assert [song["id"] for song in week["hiepLe"]] == [communion_songs[0]]


def test_a_deleted_hiep_le_song_leaves_the_list(app, admin, week_songs, communion_songs):
    communion = [week_songs["hiepLe"], *communion_songs]
    week = generate(admin, week_songs, ["THU_NAM"], hiepLe=communion).json()
    assert admin.delete(f"/api/songs/{communion[1]}").status_code == 204
    reloaded = admin.get(f"/api/presentations/{week['id']}").json()
    assert [song["id"] for song in reloaded["hiepLe"]] == [communion[0], communion[2]]
    assert admin.delete(f"/api/songs/{communion[0]}").status_code == 204
    reloaded = admin.get(f"/api/presentations/{week['id']}").json()
    assert [song["id"] for song in reloaded["hiepLe"]] == [communion[2]]
    history = admin.get("/api/presentations/history").json()
    assert [song["id"] for song in history["items"][0]["inputs"]["songs"]["hiepLe"]] == communion


def test_deleting_a_week_removes_its_files(app, admin, week_songs, communion_songs):
    week = generate(admin, week_songs, ["THU_NAM", "CN"], hiepLe=[week_songs["hiepLe"], *communion_songs]).json()
    assert len(more_song_rows(app)) == 2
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
            "presentation.deleted",
        ]


def test_only_admins_can_use_presentations(app, admin, member, anonymous, week_songs):
    week = generate(admin, week_songs, ["THU_NAM"]).json()
    file_id = week["generations"][0]["id"]
    for client, status in ((member, 403), (anonymous, 401)):
        attempts = [
            generate(client, week_songs, ["THU_NAM"]),
            client.get("/api/presentations/history"),
            client.get(f"/api/presentations/{week['id']}"),
            client.get(f"/api/presentations/{week['id']}/files/{file_id}"),
            client.get(f"/api/presentations/{week['id']}/download"),
            client.delete(f"/api/presentations/{week['id']}"),
        ]
        assert [response.status_code for response in attempts] == [status] * len(attempts)


def test_unknown_weeks_and_files_are_not_found(admin, week_songs):
    week = generate(admin, week_songs, ["THU_NAM"]).json()
    assert admin.get("/api/presentations/999999").status_code == 404
    assert admin.get(f"/api/presentations/{week['id']}/files/999999").status_code == 404
    assert generate(admin, week_songs, ["CN"], presentation_id=999999).status_code == 404


def test_a_replacement_logo_in_the_data_folder_is_used(app, admin, week_songs, tmp_path):
    from PIL import Image

    folder = app.state.settings.data_dir / "presentation"
    folder.mkdir(exist_ok=True)
    logo = folder / "separator.png"
    Image.new("RGB", (160, 90), "red").save(logo)
    try:
        week = generate(admin, week_songs, ["THU_NAM"]).json()
        prs = deck(admin, week["id"], week["generations"][0])
        pictures = [shape for slide in prs.slides for shape in slide.shapes if shape.shape_type == 13]
        assert pictures
        assert pictures[0].image.size == (160, 90)
    finally:
        logo.unlink()

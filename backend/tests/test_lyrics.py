"""Presentation lyrics of a song: verses, chorus, slides and the order they are sung in."""

from __future__ import annotations

from sqlalchemy import select

from thanhca.models import AuditLog

from helpers import error_of, song_id


def lyrics_body(**overrides):
    body = {
        "lyrics": {
            "verses": [
                {
                    "id": "verse_1",
                    "label": "1",
                    "slides": ["Lời một, dòng thứ nhất\nLời một, dòng thứ hai", "Lời một, slide hai"],
                },
                {"id": "verse_2", "label": "2", "slides": ["Lời hai"]},
            ],
            "chorus": {"id": "chorus", "label": "ĐK", "slides": ["Điệp khúc slide một", "Điệp khúc slide hai"]},
        },
        "presentationSequence": ["chorus", "verse_1", "chorus", "verse_2", "chorus"],
    }
    body.update(overrides)
    return body


def actions(app, song: int) -> list[str]:
    with app.state.db.session() as session:
        return list(session.scalars(select(AuditLog.action).where(AuditLog.song_id == song).order_by(AuditLog.id)))


def test_admin_saves_lyrics_and_everyone_signed_in_can_read_them(app, admin, member, sample_songs):
    song = song_id(app, 125)
    assert member.get(f"/api/songs/{song}").json()["hasLyrics"] is False

    response = admin.put(f"/api/songs/{song}/lyrics", json=lyrics_body())
    assert response.status_code == 200, response.text
    detail = member.get(f"/api/songs/{song}").json()
    assert detail["hasLyrics"] is True
    assert detail["lyrics"]["verses"][0] == {
        "id": "verse_1",
        "label": "1",
        "slides": ["Lời một, dòng thứ nhất\nLời một, dòng thứ hai", "Lời một, slide hai"],
    }
    assert detail["lyrics"]["chorus"]["label"] == "ĐK"
    # Repeated choruses stay: the order is kept exactly.
    assert detail["presentationSequence"] == ["chorus", "verse_1", "chorus", "verse_2", "chorus"]
    assert detail["updatedByName"] == "Anna Admin"


def test_the_library_shows_which_songs_have_presentation_data(app, admin, member, sample_songs):
    song = song_id(app, 125)
    admin.put(f"/api/songs/{song}/lyrics", json=lyrics_body())
    items = member.get("/api/songs", params={"pageSize": 100}).json()["items"]
    with_lyrics = {item["id"] for item in items if item["hasLyrics"]}
    assert with_lyrics == {song}


def test_text_is_cleaned_like_old_slides_need(app, admin, sample_songs):
    song = song_id(app, 125)
    body = lyrics_body(
        lyrics={
            "verses": [
                {"id": "verse_1", "label": " 1. ", "slides": ["  Dòng\u00a0một  \r\n\r\n\r\nDòng   hai \u200b"]}
            ],
            "chorus": {"id": "chorus", "label": "\u00d0K:", "slides": ["Điệp khúc"]},
        },
        presentationSequence=["verse_1", "chorus"],
    )
    detail = admin.put(f"/api/songs/{song}/lyrics", json=body).json()
    assert detail["lyrics"]["verses"][0] == {"id": "verse_1", "label": "1", "slides": ["Dòng một\n\nDòng hai"]}
    # The Icelandic eth (U+00D0) from old slides becomes the Vietnamese "Đ".
    assert detail["lyrics"]["chorus"]["label"] == "ĐK"


def test_a_song_may_start_with_the_chorus_or_have_no_chorus(app, admin, sample_songs):
    song = song_id(app, 125)
    no_chorus = lyrics_body(
        lyrics={"verses": [{"id": "verse_1", "label": "", "slides": ["Chỉ một đoạn"]}], "chorus": None},
        presentationSequence=["verse_1"],
    )
    detail = admin.put(f"/api/songs/{song}/lyrics", json=no_chorus).json()
    assert detail["lyrics"] == {"verses": [{"id": "verse_1", "label": "", "slides": ["Chỉ một đoạn"]}], "chorus": None}

    only_chorus = lyrics_body(
        lyrics={"verses": [], "chorus": {"id": "chorus", "label": "ĐK", "slides": ["Điệp khúc"]}},
        presentationSequence=["chorus"],
    )
    assert admin.put(f"/api/songs/{song}/lyrics", json=only_chorus).status_code == 200


def test_mistakes_are_reported_on_the_slide_or_field_concerned(app, admin, sample_songs):
    song = song_id(app, 125)
    body = lyrics_body(
        lyrics={
            "verses": [
                {"id": "verse_1", "label": "1", "slides": ["Lời một", "   "]},
                {"id": "verse_2", "label": "Một nhãn quá dài để hiển thị", "slides": ["x" * 1001]},
                {"id": "verse_3", "label": "3", "slides": []},
            ],
            "chorus": {"id": "chorus", "label": "ĐK", "slides": ["\n".join(["dòng"] * 13)]},
        },
        presentationSequence=["verse_1", "verse_9"],
    )
    response = admin.put(f"/api/songs/{song}/lyrics", json=body)
    assert response.status_code == 422
    assert error_of(response) == {
        "message": "errors.invalidInput",
        "fieldErrors": {
            "verse_1.slides.1": "errors.slideEmpty",
            "verse_2.label": "errors.labelTooLong",
            "verse_2.slides.0": "errors.slideTooLong",
            "verse_3": "errors.slidesRequired",
            "chorus.slides.0": "errors.slideTooLong",
            "presentationSequence": "errors.sequenceUnknownBlock",
        },
    }
    assert admin.get(f"/api/songs/{song}").json()["hasLyrics"] is False


def test_lyrics_need_a_block_and_an_order(app, admin, sample_songs):
    song = song_id(app, 125)
    response = admin.put(
        f"/api/songs/{song}/lyrics",
        json={"lyrics": {"verses": [], "chorus": None}, "presentationSequence": []},
    )
    assert error_of(response)["fieldErrors"] == {
        "lyrics": "errors.lyricsEmpty",
        "presentationSequence": "errors.sequenceEmpty",
    }
    too_long = lyrics_body(presentationSequence=["chorus"] * 61)
    assert error_of(admin.put(f"/api/songs/{song}/lyrics", json=too_long))["fieldErrors"] == {
        "presentationSequence": "errors.sequenceTooLong"
    }


def test_too_many_slides_in_total_are_refused(app, admin, sample_songs):
    song = song_id(app, 125)
    body = lyrics_body(
        lyrics={"verses": [], "chorus": {"id": "chorus", "label": "ĐK", "slides": [f"Slide {n}" for n in range(30)]}},
        presentationSequence=["chorus"] * 7,
    )
    assert error_of(admin.put(f"/api/songs/{song}/lyrics", json=body))["fieldErrors"] == {
        "presentationSequence": "errors.tooManyPresentationSlides"
    }


def test_verse_ids_must_be_valid_and_unique(app, admin, sample_songs):
    song = song_id(app, 125)
    for verses in (
        [{"id": "verse_1", "label": "1", "slides": ["a"]}, {"id": "verse_1", "label": "2", "slides": ["b"]}],
        [{"id": "chorus", "label": "1", "slides": ["a"]}],
        [{"id": "verse_0", "label": "1", "slides": ["a"]}],
    ):
        body = lyrics_body(lyrics={"verses": verses, "chorus": None}, presentationSequence=[verses[0]["id"]])
        response = admin.put(f"/api/songs/{song}/lyrics", json=body)
        assert response.status_code == 422
        assert error_of(response) == {"message": "errors.invalidInput"}


def test_changes_are_recorded_in_the_activity_log(app, admin, sample_songs):
    song = song_id(app, 125)
    admin.put(f"/api/songs/{song}/lyrics", json=lyrics_body())
    admin.put(f"/api/songs/{song}/lyrics", json=lyrics_body())  # unchanged: nothing recorded
    admin.put(f"/api/songs/{song}/lyrics", json=lyrics_body(presentationSequence=["verse_1", "chorus"]))
    cleared = admin.delete(f"/api/songs/{song}/lyrics")
    assert cleared.status_code == 200
    assert cleared.json()["hasLyrics"] is False
    assert cleared.json()["lyrics"] is None
    assert actions(app, song) == ["song.lyrics_added", "song.lyrics_updated", "song.lyrics_cleared"]

    history = admin.get(f"/api/songs/{song}/history").json()
    updated = next(entry for entry in history if entry["action"] == "song.lyrics_updated")
    assert updated["details"] == {"sequence": "1, ĐK", "verses": 2, "slides": 4}


def test_the_editor_can_ask_how_slides_will_fit_without_saving(app, admin, sample_songs):
    song = song_id(app, 125)
    long_slide = " ".join(["Xin cho lòng chúng con luôn mở rộng chờ mong Chúa đến."] * 5)
    body = lyrics_body(title="Xin Dâng Lời Cảm Tạ")
    body["lyrics"]["verses"][1]["slides"] = [long_slide, ""]
    response = admin.post("/api/presentation-fit", json=body)
    assert response.status_code == 200, response.text
    fit = response.json()
    assert (fit["preferredSize"], fit["minimumSize"]) == (80, 72)
    hints = {(hint["blockId"], hint["index"]): hint for hint in fit["slides"]}
    assert hints[("chorus", 0)] == {"blockId": "chorus", "index": 0, "size": 80, "parts": 1}
    assert hints[("verse_2", 0)]["parts"] > 1
    # An empty slide cannot be measured (saving would refuse it); nothing was saved.
    assert ("verse_2", 1) not in hints
    assert admin.get(f"/api/songs/{song}").json()["hasLyrics"] is False
    assert actions(app, song) == []


def test_members_cannot_change_lyrics(app, member, sample_songs):
    song = song_id(app, 125)
    assert member.put(f"/api/songs/{song}/lyrics", json=lyrics_body()).status_code == 403
    assert member.delete(f"/api/songs/{song}/lyrics").status_code == 403
    assert member.post("/api/presentation-fit", json=lyrics_body()).status_code == 403


def test_unknown_songs_are_not_found(admin):
    assert admin.put("/api/songs/999999/lyrics", json=lyrics_body()).status_code == 404
    assert admin.delete("/api/songs/999999/lyrics").status_code == 404


def test_a_song_with_lyrics_can_be_deleted(app, admin, sample_songs):
    song = song_id(app, 125)
    admin.put(f"/api/songs/{song}/lyrics", json=lyrics_body())
    assert admin.delete(f"/api/songs/{song}").status_code == 204
    assert admin.get(f"/api/songs/{song}").status_code == 404

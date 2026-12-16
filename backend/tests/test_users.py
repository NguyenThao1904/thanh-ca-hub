"""User management by admins, and the activity log."""

from __future__ import annotations

import pytest

from thanhca.errors import AppError
from thanhca.models import User
from thanhca.schemas import UpdateUserInput
from thanhca.services import users

from helpers import PASSWORD, error_of, make_user, new_client


def user_id(admin, username: str) -> int:
    return next(user["id"] for user in admin.get("/api/users").json() if user["username"] == username)


def me(admin) -> int:
    return admin.get("/api/session").json()["user"]["id"]


def test_create_a_member_who_can_then_sign_in(app, admin):
    response = admin.post(
        "/api/users",
        json={
            "displayName": " Bình  Trần ",
            "username": " Bình.Trần ",
            "role": "member",
            "password": "temporary-pass",
        },
    )
    assert response.status_code == 201
    created = response.json()
    assert (created["displayName"], created["username"], created["role"], created["isActive"]) == (
        "Bình Trần",
        "binh.tran",
        "member",
        True,
    )
    assert created["lastSignInAt"] is None

    login = new_client(app).post("/api/auth/login", json={"username": "binh.tran", "password": "temporary-pass"})
    assert login.status_code == 200
    assert login.json()["isAdmin"] is False


def test_new_user_validation(admin):
    response = admin.post("/api/users", json={"displayName": "", "username": "anna@choir.test", "password": "short"})
    assert error_of(response)["fieldErrors"] == {
        "displayName": "errors.required",
        "username": "errors.usernameInvalid",
        "password": "errors.passwordTooShort",
    }
    for invalid in ("", "ab", "anna nguyen", "x" * 51, None, 42):
        response = admin.post("/api/users", json={"displayName": "A", "username": invalid, "password": PASSWORD})
        assert error_of(response)["fieldErrors"] == {"username": "errors.usernameInvalid"}, invalid
    long = admin.post("/api/users", json={"displayName": "A", "username": "a.b_c-1", "password": "x" * 73})
    assert error_of(long)["fieldErrors"] == {"password": "errors.passwordTooLong"}
    duplicate = admin.post(
        "/api/users", json={"displayName": "A", "username": "ADMIN", "role": "member", "password": PASSWORD}
    )
    assert duplicate.status_code == 409
    assert error_of(duplicate)["fieldErrors"] == {"username": "errors.usernameExists"}


def test_list_users_for_admins_with_last_sign_in(app, admin):
    make_user(app, "zoe", name="Zoe")
    users = admin.get("/api/users").json()
    assert [user["displayName"] for user in users] == ["Anna Admin", "Zoe"]
    assert users[0]["lastSignInAt"] is not None


def test_change_name_and_role_with_history(app, admin):
    make_user(app, "binh", name="Bình")
    target = user_id(admin, "binh")
    response = admin.patch(
        f"/api/users/{target}", json={"displayName": "Bình Trần", "username": "Binh.Tran", "role": "admin"}
    )
    assert (response.json()["role"], response.json()["username"]) == ("admin", "binh.tran")
    entry = admin.get("/api/activity").json()["items"][0]
    assert entry["action"] == "user.updated"
    assert entry["actorName"] == "Anna Admin"
    assert entry["details"] == {
        "changes": {
            "display_name": ["Bình", "Bình Trần"],
            "username": ["binh", "binh.tran"],
            "role": ["member", "admin"],
        }
    }
    # The new username signs in; the old one no longer does.
    assert (
        new_client(app).post("/api/auth/login", json={"username": "binh.tran", "password": PASSWORD}).status_code == 200
    )
    assert new_client(app).post("/api/auth/login", json={"username": "binh", "password": PASSWORD}).status_code == 401


def test_usernames_stay_unique_when_changed(app, admin):
    make_user(app, "binh")
    target = user_id(admin, "binh")
    taken = admin.patch(f"/api/users/{target}", json={"displayName": "Bình", "username": "ADMIN", "role": "member"})
    assert taken.status_code == 409
    assert error_of(taken)["fieldErrors"] == {"username": "errors.usernameExists"}
    missing = admin.patch(f"/api/users/{target}", json={"displayName": "Bình", "role": "member"})
    assert error_of(missing)["fieldErrors"] == {"username": "errors.usernameInvalid"}


def test_admins_cannot_demote_deactivate_or_delete_themselves(admin):
    own = me(admin)
    demote = {"displayName": "Anna", "username": "admin", "role": "member"}
    assert error_of(admin.patch(f"/api/users/{own}", json=demote)) == {"message": "errors.notYourself"}
    assert admin.post(f"/api/users/{own}/active", json={"active": False}).status_code == 409
    assert admin.delete(f"/api/users/{own}").status_code == 409
    # Renaming yourself is fine.
    rename = {"displayName": "Anna A.", "username": "anna", "role": "admin"}
    assert admin.patch(f"/api/users/{own}", json=rename).status_code == 200


def test_admins_can_deactivate_each_other(app, admin):
    make_user(app, "second", role="admin")
    second = new_client(app)
    second.post("/api/auth/login", json={"username": "second", "password": PASSWORD})
    assert second.post(f"/api/users/{me(admin)}/active", json={"active": False}).status_code == 200
    assert admin.get("/api/stats").status_code == 401  # signed out at once
    assert second.post(f"/api/users/{me(second)}/active", json={"active": False}).status_code == 409


def test_the_last_active_admin_cannot_be_removed(app, admin):
    """The API never allows it (admins cannot act on themselves); the rule also protects other callers."""
    target = me(admin)
    member = make_user(app, "minh")
    with app.state.db.session() as db:
        actor = db.get(User, member.id)
        attempts = [
            lambda: users.delete_user(db, actor, target),
            lambda: users.set_active(db, actor, target, False),
            lambda: users.update_user(
                db, actor, target, UpdateUserInput(display_name="Anna", username="admin", role="member")
            ),
        ]
        for attempt in attempts:
            with pytest.raises(AppError) as error:
                attempt()
            assert error.value.message == "errors.lastAdmin"


def test_deactivating_signs_the_person_out_and_blocks_sign_in(app, admin, member):
    target = user_id(admin, "member")
    response = admin.post(f"/api/users/{target}/active", json={"active": False})
    assert response.json()["isActive"] is False
    assert member.get("/api/stats").status_code == 401
    login = new_client(app).post("/api/auth/login", json={"username": "member", "password": PASSWORD})
    assert error_of(login) == {"message": "login.inactive"}

    admin.post(f"/api/users/{target}/active", json={"active": True})
    assert member.post("/api/auth/login", json={"username": "member", "password": PASSWORD}).status_code == 200
    actions = [entry["action"] for entry in admin.get("/api/activity").json()["items"]]
    assert actions[:2] == ["user.activated", "user.deactivated"]


def test_reset_password_signs_the_person_out(app, admin, member):
    target = user_id(admin, "member")
    assert admin.post(f"/api/users/{target}/password", json={"password": "brand new pass"}).status_code == 204
    assert member.get("/api/stats").status_code == 401
    assert (
        new_client(app).post("/api/auth/login", json={"username": "member", "password": "brand new pass"}).status_code
        == 200
    )
    short = admin.post(f"/api/users/{target}/password", json={"password": "1234"})
    assert error_of(short)["fieldErrors"] == {"password": "errors.passwordTooShort"}


def test_deleted_users_keep_their_name_in_the_history(app, admin):
    make_user(app, "second", role="admin", name="Second Admin")
    second = new_client(app)
    second.post("/api/auth/login", json={"username": "second", "password": PASSWORD})
    category = second.post("/api/categories", json={"name": "Tạm", "code": "TM", "binderCount": 1}).json()
    song = second.post(
        "/api/songs", json={"categoryId": category["id"], "binderNumber": 1, "pageNumber": 1, "title": "Bài Mới"}
    ).json()
    assert admin.delete(f"/api/users/{user_id(admin, 'second')}").status_code == 204

    detail = admin.get(f"/api/songs/{song['id']}").json()
    assert detail["createdByName"] is None
    names = {entry["actorName"] for entry in admin.get("/api/activity").json()["items"]}
    assert "Second Admin" in names


def test_activity_is_paginated_and_links_only_existing_songs(app, admin):
    category = admin.post("/api/categories", json={"name": "Tạm", "code": "TM", "binderCount": 1}).json()
    for page in range(1, 56):
        admin.post(
            "/api/songs",
            json={"categoryId": category["id"], "binderNumber": 1, "pageNumber": page, "title": f"Bài {page}"},
        )
    first = admin.get("/api/activity").json()
    # 55 songs, the category, and the admin account created for the test.
    assert (first["total"], first["pageSize"], len(first["items"])) == (57, 50, 50)
    assert first["items"][0]["summary"] == "TM-1.55 · Bài 55"
    assert first["items"][0]["songExists"] is True
    second = admin.get("/api/activity", params={"page": 2}).json()
    assert len(second["items"]) == 7
    assert [entry["action"] for entry in second["items"][-2:]] == ["category.created", "user.created"]

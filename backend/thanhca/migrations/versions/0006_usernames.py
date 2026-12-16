"""Usernames instead of email addresses to sign in.

Each account gets the part of its email address before the "@" as its username
("Anna.Nguyen@example.org" -> "anna.nguyen"), made valid and unique: "user<id>" when too little is
left, a number added when two are the same. Admins can change it on the Users page.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16
"""

import re
import unicodedata
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Same rule as schemas.clean_username, copied so that this migration never changes.
MIN_LENGTH, MAX_LENGTH = 3, 50
_NOT_ALLOWED = re.compile(r"[^a-z0-9._-]")


def _base(email: str, user_id: int) -> str:
    local = email.split("@", 1)[0]
    decomposed = unicodedata.normalize("NFD", local.replace("đ", "d").replace("Đ", "D"))
    plain = "".join(char for char in decomposed if not unicodedata.combining(char)).lower()
    base = _NOT_ALLOWED.sub("", plain)[:MAX_LENGTH]
    return base if len(base) >= MIN_LENGTH else f"user{user_id}"


def _unique(base: str, taken: set[str]) -> str:
    candidate, number = base, 2
    while candidate in taken:
        suffix = str(number)
        candidate, number = base[: MAX_LENGTH - len(suffix)] + suffix, number + 1
    return candidate


def upgrade() -> None:
    # RENAME COLUMN changes the table in place (SQLite 3.25+, PostgreSQL). Rebuilding it, as
    # batch mode does on SQLite, would delete every session and clear "created by" everywhere
    # (foreign keys). The unique constraint keeps its name, uq_users_email.
    op.execute("ALTER TABLE users RENAME COLUMN email TO username")

    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, username FROM users ORDER BY id")).all()
    taken: set[str] = set()
    new_names: dict[int, str] = {}
    for user_id, email in rows:
        new_names[user_id] = _unique(_base(email, user_id), taken)
        taken.add(new_names[user_id])
    update = sa.text("UPDATE users SET username = :username WHERE id = :id")
    # Two steps, so that no new username meets an old value still in the table (unique).
    for user_id in new_names:
        bind.execute(update, {"username": f"@{user_id}", "id": user_id})
    for user_id, username in new_names.items():
        bind.execute(update, {"username": username, "id": user_id})


def downgrade() -> None:
    # The usernames stay as they are: the email addresses are gone.
    op.execute("ALTER TABLE users RENAME COLUMN username TO email")

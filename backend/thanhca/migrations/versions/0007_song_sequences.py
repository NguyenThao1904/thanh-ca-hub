"""A week's own order of a song ("Thứ tự hát"): some verses only, or another order than the song's.

One nullable JSON column, so no change to existing data: weeks saved before follow each song's
own order, as they did.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OptionalJson = sa.JSON(none_as_null=True).with_variant(postgresql.JSONB(none_as_null=True), "postgresql")


def upgrade() -> None:
    # A plain ADD COLUMN on SQLite too: batch mode would rebuild weekly_presentations, and with
    # foreign keys on, dropping the old table deletes its songs and generated files.
    op.add_column("weekly_presentations", sa.Column("song_sequences", OptionalJson, nullable=True))


def downgrade() -> None:
    # DROP COLUMN in place (SQLite 3.35+), for the same reason.
    op.drop_column("weekly_presentations", "song_sequences")

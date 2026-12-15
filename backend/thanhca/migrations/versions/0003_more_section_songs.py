"""Several songs in a section of the weekly input (Hiệp lễ): the songs after the first one.

Only adds a table: the first song of each section stays in its weekly_presentations column.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "weekly_presentation_songs",
        sa.Column("id", BigId, nullable=False),
        sa.Column("presentation_id", BigId, nullable=False),
        sa.Column("section", sa.String(10), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("song_id", BigId, nullable=False),
        sa.CheckConstraint(
            "section in ('nhap_le', 'dang_le', 'hiep_le', 'ket_le')", name=op.f("ck_weekly_presentation_songs_section")
        ),
        sa.CheckConstraint("position >= 1", name=op.f("ck_weekly_presentation_songs_position")),
        sa.ForeignKeyConstraint(
            ["presentation_id"],
            ["weekly_presentations.id"],
            name=op.f("fk_weekly_presentation_songs_presentation_id_weekly_presentations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["song_id"], ["songs.id"], name=op.f("fk_weekly_presentation_songs_song_id_songs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_weekly_presentation_songs")),
        sa.UniqueConstraint(
            "presentation_id",
            "section",
            "position",
            name=op.f("uq_weekly_presentation_songs_presentation_id_section_position"),
        ),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_weekly_presentation_songs_song_id"), "weekly_presentation_songs", ["song_id"])


def downgrade() -> None:
    op.drop_table("weekly_presentation_songs")

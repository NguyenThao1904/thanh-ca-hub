"""Weekly PowerPoint decks: presentation lyrics on songs, weekly input, generation history.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
Timestamp = sa.DateTime(timezone=True)
Json = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
OptionalJson = sa.JSON(none_as_null=True).with_variant(postgresql.JSONB(none_as_null=True), "postgresql")
SONG_SLOTS = ("nhap_le", "dang_le", "hiep_le", "ket_le")


def upgrade() -> None:
    op.add_column("songs", sa.Column("lyrics", OptionalJson, nullable=True))
    op.add_column("songs", sa.Column("presentation_sequence", OptionalJson, nullable=True))

    op.create_table(
        "weekly_presentations",
        sa.Column("id", BigId, nullable=False),
        *(sa.Column(f"{slot}_song_id", BigId, nullable=True) for slot in SONG_SLOTS),
        sa.Column("dap_ca_title", sa.String(200), nullable=False),
        sa.Column("dap_ca_text", sa.Text(), nullable=False),
        sa.Column("alleluia_text", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", Timestamp, nullable=False),
        sa.Column("updated_at", Timestamp, nullable=False),
        sa.Column("created_by", BigId, nullable=True),
        sa.Column("updated_by", BigId, nullable=True),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_weekly_presentations_revision")),
        *(
            sa.ForeignKeyConstraint(
                [f"{slot}_song_id"],
                ["songs.id"],
                name=op.f(f"fk_weekly_presentations_{slot}_song_id_songs"),
                ondelete="SET NULL",
            )
            for slot in SONG_SLOTS
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_weekly_presentations_created_by_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name=op.f("fk_weekly_presentations_updated_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_weekly_presentations")),
        sqlite_autoincrement=True,
    )
    for column in [*(f"{slot}_song_id" for slot in SONG_SLOTS), "created_at", "created_by", "updated_by"]:
        op.create_index(op.f(f"ix_weekly_presentations_{column}"), "weekly_presentations", [column])

    op.create_table(
        "presentation_generations",
        sa.Column("id", BigId, nullable=False),
        sa.Column("presentation_id", BigId, nullable=False),
        sa.Column("batch", sa.String(32), nullable=False),
        sa.Column("presentation_type", sa.String(10), nullable=False),
        sa.Column("template_version", sa.String(40), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("storage_key", sa.String(100), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("slide_count", sa.Integer(), nullable=True),
        sa.Column("warnings", Json, nullable=False),
        sa.Column("error_message", sa.String(200), nullable=True),
        sa.Column("inputs", Json, nullable=False),
        sa.Column("created_at", Timestamp, nullable=False),
        sa.Column("created_by", BigId, nullable=True),
        sa.CheckConstraint(
            "presentation_type in ('THU_NAM', 'CN')", name=op.f("ck_presentation_generations_presentation_type")
        ),
        sa.CheckConstraint("status in ('succeeded', 'failed')", name=op.f("ck_presentation_generations_status")),
        sa.CheckConstraint(
            "status = 'failed' or storage_key is not null", name=op.f("ck_presentation_generations_file")
        ),
        sa.ForeignKeyConstraint(
            ["presentation_id"],
            ["weekly_presentations.id"],
            name=op.f("fk_presentation_generations_presentation_id_weekly_presentations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_presentation_generations_created_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_presentation_generations")),
        sa.UniqueConstraint("storage_key", name=op.f("uq_presentation_generations_storage_key")),
        sqlite_autoincrement=True,
    )
    for column in ("presentation_id", "batch", "created_at", "created_by"):
        op.create_index(op.f(f"ix_presentation_generations_{column}"), "presentation_generations", [column])


def downgrade() -> None:
    op.drop_table("presentation_generations")
    op.drop_table("weekly_presentations")
    with op.batch_alter_table("songs") as batch:
        batch.drop_column("presentation_sequence")
        batch.drop_column("lyrics")

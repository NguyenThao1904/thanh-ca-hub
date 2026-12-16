"""Pictures for the first slide of a deck, and which picture each generated file used.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
Timestamp = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "presentation_images",
        sa.Column("id", BigId, nullable=False),
        sa.Column("storage_key", sa.String(100), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("created_at", Timestamp, nullable=False),
        sa.Column("created_by", BigId, nullable=True),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_presentation_images_created_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_presentation_images")),
        sa.UniqueConstraint("storage_key", name=op.f("uq_presentation_images_storage_key")),
        sqlite_autoincrement=True,
    )
    for column in ("created_at", "created_by"):
        op.create_index(op.f(f"ix_presentation_images_{column}"), "presentation_images", [column])

    # On SQLite this rebuilds presentation_generations (nothing refers to it, so no row is lost).
    with op.batch_alter_table("presentation_generations") as batch:
        batch.add_column(sa.Column("cover_image_id", BigId, nullable=True))
        batch.create_index(op.f("ix_presentation_generations_cover_image_id"), ["cover_image_id"])
        batch.create_foreign_key(
            op.f("fk_presentation_generations_cover_image_id_presentation_images"),
            "presentation_images",
            ["cover_image_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("presentation_generations") as batch:
        batch.drop_constraint(
            op.f("fk_presentation_generations_cover_image_id_presentation_images"), type_="foreignkey"
        )
        batch.drop_index(op.f("ix_presentation_generations_cover_image_id"))
        batch.drop_column("cover_image_id")
    op.drop_table("presentation_images")

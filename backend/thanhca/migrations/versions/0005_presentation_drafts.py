"""Drafts of a week ("Lưu nháp"): the deck settings are kept with the week, so a week saved
before its PowerPoint is made opens as it was left: Thứ 5 or CN, the file name and the picture of
the first slide.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")

TYPE_CHECK = "presentation_type in ('THU_NAM', 'CN')"
CHECK_NAME = "ck_weekly_presentations_presentation_type"
INDEX_NAME = "ix_weekly_presentations_cover_image_id"


def upgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        # SQLite adds a column with its own constraints, never a constraint to a table. Batch mode
        # would rebuild weekly_presentations, and with foreign keys on, dropping the old table
        # deletes the rows referring to it (its songs and generated files).
        op.execute(
            "ALTER TABLE weekly_presentations ADD COLUMN presentation_type VARCHAR(10) "
            f"CONSTRAINT {CHECK_NAME} CHECK ({TYPE_CHECK})"
        )
    else:
        op.add_column("weekly_presentations", sa.Column("presentation_type", sa.String(10), nullable=True))
        op.create_check_constraint(op.f(CHECK_NAME), "weekly_presentations", TYPE_CHECK)
    op.add_column("weekly_presentations", sa.Column("file_name", sa.String(100), nullable=True))
    # No foreign key, for the same reason (see WeeklyPresentation.cover_image_id).
    op.add_column("weekly_presentations", sa.Column("cover_image_id", BigId, nullable=True))
    op.create_index(op.f(INDEX_NAME), "weekly_presentations", ["cover_image_id"])


def downgrade() -> None:
    op.drop_index(op.f(INDEX_NAME), table_name="weekly_presentations")
    op.drop_column("weekly_presentations", "cover_image_id")
    op.drop_column("weekly_presentations", "file_name")
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint(op.f(CHECK_NAME), "weekly_presentations", type_="check")
    op.drop_column("weekly_presentations", "presentation_type")

"""The week of the liturgical year a week's decks are made for: week number, year (A, B, C) and
season ("MV"), which make the usual file name ("Thứ Năm 1B MV") and the Thursday title.

Three nullable columns, so no change to existing data.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = ("week_number", "liturgical_year", "season")


def upgrade() -> None:
    # Plain ADD COLUMN, also on SQLite: batch mode would rebuild weekly_presentations, and with
    # foreign keys on, dropping the old table deletes its songs and generated files.
    op.add_column("weekly_presentations", sa.Column("week_number", sa.Integer(), nullable=True))
    op.add_column("weekly_presentations", sa.Column("liturgical_year", sa.String(1), nullable=True))
    op.add_column("weekly_presentations", sa.Column("season", sa.String(10), nullable=True))


def downgrade() -> None:
    for column in reversed(COLUMNS):
        op.drop_column("weekly_presentations", column)

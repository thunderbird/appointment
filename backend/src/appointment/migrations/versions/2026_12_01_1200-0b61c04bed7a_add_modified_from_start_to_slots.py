"""add modified_from_start to slots table

Adds the original start time of a slot whose modification is awaiting the
booker's decision, so an expired modification can be reverted cleanly.

Revision ID: 0b61c04bed7a
Revises: e0edc48b1a2d
Create Date: 2026-12-01 12:00:00.000000

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0b61c04bed7a'
down_revision = 'e0edc48b1a2d'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('slots', sa.Column('modified_from_start', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('slots', 'modified_from_start')

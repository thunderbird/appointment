"""add time_access_lost to subscribers table

Revision ID: f1a2b3c4d5e6
Revises: e0edc48b1a2d
Create Date: 2026-12-23 15:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f1a2b3c4d5e6'
down_revision = 'e0edc48b1a2d'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('subscribers', sa.Column('time_access_lost', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('subscribers', 'time_access_lost')

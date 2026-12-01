"""add expired to booking status enum

Revision ID: 136480db3aea
Revises: e0edc48b1a2d
Create Date: 2026-12-01 13:00:00.000000

Adds the `expired` booking status for booking requests whose decision
window (booking_expires_at) lapsed undecided; the expiry consumer
transitions requested slots to it after deleting the remote hold event.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '136480db3aea'
down_revision = 'e0edc48b1a2d'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        'slots',
        'booking_status',
        existing_type=sa.Enum('none', 'requested', 'booked', 'declined', 'cancelled', 'modified'),
        type_=sa.Enum('none', 'requested', 'booked', 'declined', 'cancelled', 'modified', 'expired'),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        'slots',
        'booking_status',
        existing_type=sa.Enum('none', 'requested', 'booked', 'declined', 'cancelled', 'modified', 'expired'),
        type_=sa.Enum('none', 'requested', 'booked', 'declined', 'cancelled', 'modified'),
        existing_nullable=True,
    )

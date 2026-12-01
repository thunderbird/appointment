"""add expired to booking status enum

Revision ID: 136480db3aea
Revises: e0edc48b1a2d
Create Date: 2026-12-01 13:00:00.000000

Adds the `expired` booking status for booking requests whose decision
window (booking_expires_at) lapsed undecided; the expiry consumer
transitions requested slots to it after deleting the remote hold event.

PostgreSQL note: the live `slots.booking_status` column is a native
PostgreSQL enum type named `bookingstatus` (created from the model
metadata), so the label is added with ALTER TYPE ... ADD VALUE. The
original body used op.alter_column with an unnamed sa.Enum, which
SQLAlchemy 2.0 refuses to compile for PostgreSQL ("PostgreSQL Enum
type requires a name"); that defect was caught by the first live
update-db run against PostgreSQL (the SQLite test suite stores the
enum as VARCHAR and never noticed). SQLite therefore re-renders the
column via batch mode to keep its representation in step with the
model.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '136480db3aea'
down_revision = 'e0edc48b1a2d'
branch_labels = None
depends_on = None

_OLD_VALUES = ('none', 'requested', 'booked', 'declined', 'cancelled', 'modified')
_NEW_VALUES = _OLD_VALUES + ('expired',)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        # ALTER TYPE ... ADD VALUE cannot run inside a transaction block
        # on PostgreSQL < 12 and must not be used in the same transaction
        # it is created in, so run it in an autocommit block.
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE bookingstatus ADD VALUE IF NOT EXISTS 'expired'")
    else:
        with op.batch_alter_table('slots') as batch_op:
            batch_op.alter_column(
                'booking_status',
                existing_type=sa.Enum(*_OLD_VALUES),
                type_=sa.Enum(*_NEW_VALUES),
                existing_nullable=True,
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        # PostgreSQL cannot remove a value from an enum type, so the
        # 'expired' label stays in `bookingstatus` after a downgrade.
        # This is a deliberate no-op: enum extensions are one-way on
        # PostgreSQL. The downgraded code never writes the label; any
        # rows still carrying it must be transitioned before downgrading.
        pass
    else:
        with op.batch_alter_table('slots') as batch_op:
            batch_op.alter_column(
                'booking_status',
                existing_type=sa.Enum(*_NEW_VALUES),
                type_=sa.Enum(*_OLD_VALUES),
                existing_nullable=True,
            )

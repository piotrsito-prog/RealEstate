"""job cancel

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-15 10:30:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0007'
down_revision: str | None = '0006'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = ('running', 'succeeded', 'failed')
NEW = (*OLD, 'cancelled')


def _state(values):
    return sa.Enum(*values, name='job_state', native_enum=False, create_constraint=True, length=20)


def upgrade() -> None:
    # stan `cancelled` (JOB-03) — batch odtwarza tabelę z nowym ograniczeniem CHECK
    with op.batch_alter_table('job_run', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cancel_requested_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('cancel_mode', sa.String(length=10), nullable=True))
        batch_op.alter_column('state', existing_type=_state(OLD), type_=_state(NEW),
                              existing_nullable=False)


def downgrade() -> None:
    op.execute("UPDATE job_run SET state = 'failed' WHERE state = 'cancelled'")
    with op.batch_alter_table('job_run', schema=None) as batch_op:
        batch_op.alter_column('state', existing_type=_state(NEW), type_=_state(OLD),
                              existing_nullable=False)
        batch_op.drop_column('cancel_mode')
        batch_op.drop_column('cancel_requested_at')

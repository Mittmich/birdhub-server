"""detections: track_uuid

Revision ID: 5d2e8a1c9f37
Revises: 3c1d2e4f5a6b
Create Date: 2026-12-15 13:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '5d2e8a1c9f37'
down_revision: Union[str, None] = '3c1d2e4f5a6b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('detections', sa.Column('track_uuid', sa.String(), nullable=True))
    op.create_index(op.f('ix_detections_track_uuid'), 'detections', ['track_uuid'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_detections_track_uuid'), table_name='detections')
    op.drop_column('detections', 'track_uuid')

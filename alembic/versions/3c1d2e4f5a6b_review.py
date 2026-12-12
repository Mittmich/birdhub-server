"""review: predictions and labels for recordings

Revision ID: 3c1d2e4f5a6b
Revises: 8157a8cf62c5
Create Date: 2026-12-12 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '3c1d2e4f5a6b'
down_revision: Union[str, None] = '8157a8cf62c5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'recording_predictions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('recording_id', sa.Integer(), nullable=True),
        sa.Column('trigger', sa.String(), nullable=True),
        sa.Column('predicted_positive', sa.Boolean(), nullable=True),
        sa.Column('predicted_class', sa.String(), nullable=True),
        sa.Column('longest_target_track', sa.Integer(), nullable=True),
        sa.Column('minimum_detections', sa.Integer(), nullable=True),
        sa.Column('effector_actions', sa.Integer(), nullable=True),
        sa.Column('truncated', sa.Boolean(), nullable=True),
        sa.Column('model', sa.String(), nullable=True),
        sa.Column('version', sa.String(), nullable=True),
        sa.Column('device', sa.String(), nullable=True),
        sa.Column('raw', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['recording_id'], ['recordings.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_recording_predictions_id'), 'recording_predictions', ['id'], unique=False)
    op.create_index(op.f('ix_recording_predictions_recording_id'), 'recording_predictions', ['recording_id'], unique=True)
    op.create_index(op.f('ix_recording_predictions_trigger'), 'recording_predictions', ['trigger'], unique=False)
    op.create_index(op.f('ix_recording_predictions_predicted_positive'), 'recording_predictions', ['predicted_positive'], unique=False)
    op.create_index(op.f('ix_recording_predictions_model'), 'recording_predictions', ['model'], unique=False)
    op.create_table(
        'recording_reviews',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('recording_id', sa.Integer(), nullable=True),
        sa.Column('label', sa.String(), nullable=True),
        sa.Column('notes', sa.String(), nullable=True),
        sa.Column('reviewer', sa.String(), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['recording_id'], ['recordings.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_recording_reviews_id'), 'recording_reviews', ['id'], unique=False)
    op.create_index(op.f('ix_recording_reviews_recording_id'), 'recording_reviews', ['recording_id'], unique=True)
    op.create_index(op.f('ix_recording_reviews_label'), 'recording_reviews', ['label'], unique=False)


def downgrade() -> None:
    op.drop_table('recording_reviews')
    op.drop_table('recording_predictions')

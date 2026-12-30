"""add source selection

Revision ID: 5b1f0c7d92ae
Revises: 328274901e9e
Create Date: 2026-12-31 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5b1f0c7d92ae'
down_revision: Union[str, Sequence[str], None] = '328274901e9e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'notebook_sources',
        sa.Column('is_selected', sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    # Until now every ready video started out selected, up to 10 per notebook.
    op.execute(
        """
        UPDATE notebook_sources SET is_selected = true
        WHERE id IN (
            SELECT id FROM (
                SELECT id, row_number() OVER (
                    PARTITION BY notebook_id ORDER BY created_at, id
                ) AS position
                FROM notebook_sources
                WHERE status = 'ready'
            ) AS ready
            WHERE position <= 10
        )
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('notebook_sources', 'is_selected')

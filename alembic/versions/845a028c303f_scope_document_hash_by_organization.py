"""scope document hash by organization

Revision ID: 845a028c303f
Revises: 3cf98d82d686
Create Date: 2026-11-26 21:53:55.880768

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '845a028c303f'
down_revision: Union[str, Sequence[str], None] = '3cf98d82d686'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass

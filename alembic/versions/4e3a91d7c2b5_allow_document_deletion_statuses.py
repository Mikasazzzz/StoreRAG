"""allow document deletion statuses

Revision ID: 4e3a91d7c2b5
Revises: 73a25e6ece8c
Create Date: 2026-11-15

"""
from typing import Sequence, Union

from alembic import op


revision: str = "4e3a91d7c2b5"
down_revision: Union[str, Sequence[str], None] = "73a25e6ece8c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONSTRAINT_NAME = "ck_documents_status"
TABLE_NAME = "documents"
CURRENT_STATUSES = (
    "status IN ("
    "'pending', 'processing', 'indexed', "
    "'failed', 'deleting', 'deleted'"
    ")"
)
LEGACY_STATUSES = (
    "status IN ('pending', 'processing', 'indexed', 'failed')"
)


def upgrade() -> None:
    """Add deleting/deleted to the persisted status constraint."""
    op.drop_constraint(
        CONSTRAINT_NAME,
        TABLE_NAME,
        type_="check",
    )
    op.create_check_constraint(
        CONSTRAINT_NAME,
        TABLE_NAME,
        CURRENT_STATUSES,
    )


def downgrade() -> None:
    """Restore the status constraint used by the original table."""
    op.drop_constraint(
        CONSTRAINT_NAME,
        TABLE_NAME,
        type_="check",
    )
    op.create_check_constraint(
        CONSTRAINT_NAME,
        TABLE_NAME,
        LEGACY_STATUSES,
    )

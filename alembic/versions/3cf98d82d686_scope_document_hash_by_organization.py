"""scope document hash by organization

Revision ID: 3cf98d82d686
Revises: 6ad9e55cf835
Create Date: 2026-11-26 21:45:47.663697

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3cf98d82d686'
down_revision: Union[str, Sequence[str], None] = '6ad9e55cf835'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. 添加组织字段。
    # 暂时允许 NULL，避免强行将历史文档归属某个组织。
    op.add_column(
        "documents",
        sa.Column(
            "organization_id",
            sa.String(length=32),
            nullable=True,
        ),
    )

    op.create_foreign_key(
        "fk_documents_organization",
        "documents",
        "organizations",
        ["organization_id"],
        ["id"],
    )

    op.create_index(
        "ix_documents_organization_id",
        "documents",
        ["organization_id"],
    )

    # 2. 只根据经过登记的 ACL 归属回填历史文档。
    # 没有 ACL 的历史文档继续保持 NULL，等待人工确认。
    op.execute(
        """
        UPDATE documents AS d
        SET organization_id = s.organization_id
        FROM document_access_scopes AS s
        WHERE d.document_id = s.document_id
        """
    )

    # 3. 为文档和 ACL 的组织一致性建立数据库约束。
    op.create_unique_constraint(
        "uq_documents_id_org",
        "documents",
        ["document_id", "organization_id"],
    )

    op.create_foreign_key(
        "fk_document_scope_document_org",
        "document_access_scopes",
        "documents",
        ["document_id", "organization_id"],
        ["document_id", "organization_id"],
        ondelete="CASCADE",
    )

    # 4. 先建立新的组织级唯一索引。
    op.create_index(
        "uq_documents_active_org_file_hash",
        "documents",
        ["organization_id", "file_hash"],
        unique=True,
        postgresql_where=sa.text(
            "organization_id IS NOT NULL "
            "AND file_hash IS NOT NULL "
            "AND status IN "
            "('pending', 'processing', 'indexed')"
        ),
    )

    # 5. 最后才移除旧的全局唯一索引。
    op.drop_index(
        "uq_documents_active_file_hash",
        table_name="documents",
    )

def downgrade() -> None:
    # 如果不同组织已经存在相同的有效文件哈希，
    # 恢复全局唯一索引会失败，必须拒绝不安全回滚。
    bind = op.get_bind()

    duplicate = bind.execute(
        sa.text(
            """
            SELECT file_hash
            FROM documents
            WHERE file_hash IS NOT NULL
              AND status IN (
                  'pending', 'processing', 'indexed'
              )
            GROUP BY file_hash
            HAVING COUNT(*) > 1
            LIMIT 1
            """
        )
    ).first()

    if duplicate is not None:
        raise RuntimeError(
            "存在跨组织重复文件，无法安全恢复全局唯一索引"
        )

    op.create_index(
        "uq_documents_active_file_hash",
        "documents",
        ["file_hash"],
        unique=True,
        postgresql_where=sa.text(
            "file_hash IS NOT NULL AND "
            "status IN ('pending', 'processing', 'indexed')"
        ),
    )

    op.drop_index(
        "uq_documents_active_org_file_hash",
        table_name="documents",
    )

    op.drop_constraint(
        "fk_document_scope_document_org",
        "document_access_scopes",
        type_="foreignkey",
    )

    op.drop_constraint(
        "uq_documents_id_org",
        "documents",
        type_="unique",
    )

    op.drop_index(
        "ix_documents_organization_id",
        table_name="documents",
    )

    op.drop_constraint(
        "fk_documents_organization",
        "documents",
        type_="foreignkey",
    )

    op.drop_column(
        "documents",
        "organization_id",
    )
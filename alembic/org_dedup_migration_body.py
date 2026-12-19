"""组织级文档哈希去重迁移：只包含 upgrade/downgrade 函数。

重要：
1. 此文件故意放在 alembic/ 目录，而不是 alembic/versions/。
2. 请先在自己的项目运行：
       alembic heads
       alembic revision -m "scope document hash by organization"
3. 将下面的两个函数及 import 粘贴到 Alembic 刚生成的版本文件，
   保留它自动生成的 revision 和 down_revision。
4. 只适用于已完成 identity、文档 ACL 相关迁移的 PostgreSQL。
5. 请停上传/后台任务、先备份，再检查并执行升级。
"""

from alembic import op
import sqlalchemy as sa


OLD_INDEX = "uq_documents_active_file_hash"
NEW_INDEX = "uq_documents_active_org_file_hash"
ACTIVE_CONDITION = (
    "organization_id IS NOT NULL "
    "AND file_hash IS NOT NULL "
    "AND status IN ('pending', 'processing', 'indexed')"
)
LEGACY_CONDITION = (
    "file_hash IS NOT NULL "
    "AND status IN ('pending', 'processing', 'indexed')"
)


def _require_postgres_and_prerequisites() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        raise RuntimeError("此迁移只针对 PostgreSQL")

    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    needed = {
        "documents",
        "organizations",
        "users",
        "memberships",
        "document_access_scopes",
        "document_read_grants",
    }
    missing = needed - tables
    if missing:
        raise RuntimeError(
            "请先完成身份和 ACL 的数据库迁移，缺少表："
            + ", ".join(sorted(missing))
        )

    document_columns = {
        column["name"] for column in inspector.get_columns("documents")
    }
    if "organization_id" in document_columns:
        raise RuntimeError(
            "documents.organization_id 已存在，请先核对是否已执行过本次迁移"
        )

    indexes = {
        index["name"] for index in inspector.get_indexes("documents")
    }
    if OLD_INDEX not in indexes:
        raise RuntimeError(
            f"旧唯一索引 {OLD_INDEX} 不存在，不能假定数据库仍是旧版结构"
        )


def upgrade() -> None:
    """从全局哈希唯一改为组织内哈希唯一。"""

    _require_postgres_and_prerequisites()

    # 1. 新列暂允许 NULL，只为尚未人工归属的历史文档保留数据。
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

    # 2. 只相信已登记的 ACL 所属组织；未知历史文档保留 NULL。
    op.execute(
        """
        UPDATE documents AS d
        SET organization_id = s.organization_id
        FROM document_access_scopes AS s
        WHERE d.document_id = s.document_id
        """
    )

    # 3. 父表上增加被复合外键引用的唯一约束。
    op.create_unique_constraint(
        "uq_documents_id_org",
        "documents",
        ["document_id", "organization_id"],
    )

    # 4. 在数据库层保证“文档主表组织 == ACL 组织”。
    op.create_foreign_key(
        "fk_document_scope_document_org",
        "document_access_scopes",
        "documents",
        ["document_id", "organization_id"],
        ["document_id", "organization_id"],
        ondelete="CASCADE",
    )

    # 5. 先建新唯一索引，再移除旧的全局唯一索引。
    op.create_index(
        NEW_INDEX,
        "documents",
        ["organization_id", "file_hash"],
        unique=True,
        postgresql_where=sa.text(ACTIVE_CONDITION),
    )

    op.drop_index(
        OLD_INDEX,
        table_name="documents",
    )


def downgrade() -> None:
    """条件允许时恢复全局哈希唯一索引。"""

    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        raise RuntimeError("此迁移只针对 PostgreSQL")

    # 不同组织可能已有相同文件的独立记录。
    # 若发现重复，绝不能直接恢复全局唯一索引或自动删文档。
    duplicate = bind.execute(
        sa.text(
            """
            SELECT file_hash
            FROM documents
            WHERE file_hash IS NOT NULL
              AND status IN ('pending', 'processing', 'indexed')
            GROUP BY file_hash
            HAVING COUNT(*) > 1
            LIMIT 1
            """
        )
    ).first()

    if duplicate is not None:
        raise RuntimeError(
            "存在跨组织重复哈希，无法安全回滚到全局唯一索引；"
            "请先评估数据迁移方案，不能自动删除数据"
        )

    op.create_index(
        OLD_INDEX,
        "documents",
        ["file_hash"],
        unique=True,
        postgresql_where=sa.text(LEGACY_CONDITION),
    )

    op.drop_index(
        NEW_INDEX,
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

"""PostgreSQL ACL 数据完整性验证（默认跳过；只执行 SELECT）。

启用：
    KNOWFLOW_ACL_DB_LIVE=1
    KNOWFLOW_ACL_DATABASE_URL=postgresql+psycopg://...
    python -m pytest tests/test_acl_postgres_integrity.py -v

只在隔离测试库或你明确授权的数据库中运行。
"""
from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, text


@pytest.fixture(scope="module")
def engine():
    if os.getenv("KNOWFLOW_ACL_DB_LIVE") != "1":
        pytest.skip("未启用 PostgreSQL 实时验证：KNOWFLOW_ACL_DB_LIVE=1")
    dsn = os.getenv("KNOWFLOW_ACL_DATABASE_URL", "").strip()
    if not dsn:
        pytest.fail("缺少 KNOWFLOW_ACL_DATABASE_URL，不能把缺配置当成通过")
    if not dsn.startswith("postgresql"):
        pytest.fail("此验收只针对 PostgreSQL")
    db = create_engine(dsn, pool_pre_ping=True, connect_args={"connect_timeout": 10})
    try:
        yield db
    finally:
        db.dispose()


def read_one(engine, query, params=None):
    with engine.connect() as conn:
        # 强制这个连接的当前事务只读，避免验收脚本意外产生写入。
        conn.execute(text("SET TRANSACTION READ ONLY"))
        return conn.execute(text(query), params or {}).scalar_one()


def test_required_tables_exist(engine):
    for table in (
        "documents", "document_access_scopes",
        "document_read_grants", "organizations", "users", "memberships",
    ):
        count = read_one(
            engine,
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_name = :name",
            {"name": table},
        )
        assert count == 1, f"尚未迁移表：{table}"


def test_org_scoped_unique_index_is_active(engine):
    indexes = read_one(
        engine,
        """
        SELECT COUNT(*)
        FROM pg_indexes
        WHERE schemaname = current_schema()
          AND tablename = 'documents'
          AND indexname = 'uq_documents_active_org_file_hash'
          AND indexdef ILIKE '%UNIQUE%'
        """,
    )
    assert indexes == 1, "没有有效的组织级联合唯一索引"


def test_global_hash_unique_index_is_removed(engine):
    old_count = read_one(
        engine,
        """
        SELECT COUNT(*)
        FROM pg_indexes
        WHERE schemaname = current_schema()
          AND tablename = 'documents'
          AND indexname = 'uq_documents_active_file_hash'
        """,
    )
    assert old_count == 0, "旧全局哈希唯一索引仍在，会影响跨组织上传"


def test_no_active_duplicate_hash_within_org(engine):
    count = read_one(
        engine,
        """
        SELECT COUNT(*)
        FROM (
            SELECT organization_id, file_hash
            FROM documents
            WHERE organization_id IS NOT NULL
              AND file_hash IS NOT NULL
              AND status IN ('pending', 'processing', 'indexed')
            GROUP BY organization_id, file_hash
            HAVING COUNT(*) > 1
        ) duplicates
        """,
    )
    assert count == 0, "同组织存在重复活跃文件哈希"


def test_document_org_matches_acl_scope(engine):
    count = read_one(
        engine,
        """
        SELECT COUNT(*)
        FROM document_access_scopes s
        JOIN documents d ON d.document_id = s.document_id
        WHERE s.organization_id IS DISTINCT FROM d.organization_id
        """,
    )
    assert count == 0, "文档和 ACL 记录的组织归属不一致"


def test_assigned_active_document_cannot_lack_scope(engine):
    count = read_one(
        engine,
        """
        SELECT COUNT(*)
        FROM documents d
        LEFT JOIN document_access_scopes s ON s.document_id = d.document_id
        WHERE d.organization_id IS NOT NULL
          AND d.status IN ('pending', 'processing', 'indexed')
          AND s.document_id IS NULL
        """,
    )
    assert count == 0, "有组织归属的活跃文档缺少 ACL Scope"


def test_unassigned_legacy_document_cannot_have_scope(engine):
    count = read_one(
        engine,
        """
        SELECT COUNT(*)
        FROM documents d
        JOIN document_access_scopes s ON s.document_id = d.document_id
        WHERE d.organization_id IS NULL
        """,
    )
    assert count == 0, "历史无组织文档被错误分配了 ACL"


def test_document_owner_is_member_of_same_org(engine):
    count = read_one(
        engine,
        """
        SELECT COUNT(*)
        FROM document_access_scopes s
        LEFT JOIN memberships m
          ON s.owner_id = m.user_id
         AND s.organization_id = m.organization_id
        WHERE m.user_id IS NULL
        """,
    )
    assert count == 0, "存在所属组织内无成员资格的文档所有者"


def test_reader_grants_are_same_org_as_document_and_membership(engine):
    count = read_one(
        engine,
        """
        SELECT COUNT(*)
        FROM document_read_grants g
        LEFT JOIN document_access_scopes s
          ON g.document_id = s.document_id
         AND g.organization_id = s.organization_id
        LEFT JOIN memberships m
          ON g.reader_id = m.user_id
         AND g.organization_id = m.organization_id
        WHERE s.document_id IS NULL OR m.user_id IS NULL
        """,
    )
    assert count == 0, "存在跨组织、无效成员或无对应文档的分享记录"

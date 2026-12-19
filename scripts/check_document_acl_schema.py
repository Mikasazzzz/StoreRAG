"""迁移后只读核查 PostgreSQL 文档组织归属与 ACL 一致性。

项目根目录运行：
    python -m scripts.check_document_acl_schema

这个脚本不会修改数据库数据。
"""

from sqlalchemy import text

from app.db.session import SessionLocal


CHECKS = {
    "org_scope_mismatch": """
        SELECT COUNT(*)
        FROM documents AS d
        JOIN document_access_scopes AS s
          ON d.document_id = s.document_id
        WHERE d.organization_id IS DISTINCT FROM s.organization_id
    """,
    "active_same_org_duplicate_hash": """
        SELECT COUNT(*)
        FROM (
            SELECT organization_id, file_hash
            FROM documents
            WHERE organization_id IS NOT NULL
              AND file_hash IS NOT NULL
              AND status IN ('pending', 'processing', 'indexed')
            GROUP BY organization_id, file_hash
            HAVING COUNT(*) > 1
        ) AS duplicates
    """,
    "legacy_unassigned_org": """
        SELECT COUNT(*)
        FROM documents
        WHERE organization_id IS NULL
    """,
    "assigned_org_without_acl": """
        SELECT COUNT(*)
        FROM documents AS d
        LEFT JOIN document_access_scopes AS s
          ON s.document_id = d.document_id
        WHERE d.organization_id IS NOT NULL
          AND s.document_id IS NULL
          AND d.status != 'deleted'
    """,
}


def main() -> None:
    print("KnowFlow 文档组织与 ACL 只读核查")
    with SessionLocal() as db:
        results = {
            name: int(db.execute(text(statement)).scalar_one())
            for name, statement in CHECKS.items()
        }

    for name, count in results.items():
        print(f"{name}: {count}")

    critical = (
        results["org_scope_mismatch"]
        + results["active_same_org_duplicate_hash"]
        + results["assigned_org_without_acl"]
    )
    if critical:
        raise SystemExit(
            "发现数据库不一致或缺少 ACL；"
            "请先停止对外服务并处理，不能自动开放文档"
        )

    if results["legacy_unassigned_org"]:
        print(
            "注意：仍有历史文档未分配组织，"
            "必须保持默认拒绝读取，待人工核实归属。"
        )

    print("本次已核对的组织与 ACL 约束未发现明显异常。")


if __name__ == "__main__":
    main()

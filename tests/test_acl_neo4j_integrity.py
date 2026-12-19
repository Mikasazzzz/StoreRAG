"""Neo4j 逐跳来源一致性验收（默认跳过，全部只读 Cypher）。

启用：
  KNOWFLOW_ACL_NEO4J_LIVE=1
  KNOWFLOW_NEO4J_URI=bolt://127.0.0.1:7687
  KNOWFLOW_NEO4J_USER=neo4j
  KNOWFLOW_NEO4J_PASSWORD=...
  KNOWFLOW_NEO4J_DATABASE=neo4j
  python -m pytest tests/test_acl_neo4j_integrity.py -v
"""
from __future__ import annotations

import os
import pytest


@pytest.fixture(scope="module")
def session():
    if os.getenv("KNOWFLOW_ACL_NEO4J_LIVE") != "1":
        pytest.skip("未启用 Neo4j 实时验证：KNOWFLOW_ACL_NEO4J_LIVE=1")
    try:
        from neo4j import GraphDatabase
    except ImportError:
        pytest.fail("已启用 Neo4j 验收但没有安装 neo4j 驱动")

    required = (
        "KNOWFLOW_NEO4J_URI",
        "KNOWFLOW_NEO4J_USER",
        "KNOWFLOW_NEO4J_PASSWORD",
    )
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        pytest.fail("Neo4j 连接配置缺失：" + ", ".join(missing))

    driver = GraphDatabase.driver(
        os.environ["KNOWFLOW_NEO4J_URI"],
        auth=(
            os.environ["KNOWFLOW_NEO4J_USER"],
            os.environ["KNOWFLOW_NEO4J_PASSWORD"],
        ),
        connection_timeout=15,
    )
    try:
        with driver.session(
            database=os.getenv("KNOWFLOW_NEO4J_DATABASE", "neo4j"),
            default_access_mode="READ",
        ) as s:
            yield s
    finally:
        driver.close()


def _count(session, cypher) -> int:
    result = session.run(cypher).single()
    return int(result["n"])


def test_ready_docs_have_trusted_org(session):
    n = _count(session, """
        MATCH (d:SourceDoc)
        WHERE d.ready = true
          AND (d.organization_id IS NULL OR d.organization_id = '')
        RETURN count(d) AS n
    """)
    assert n == 0, "已发布 SourceDoc 缺少组织 ID"


def test_ready_doc_chunks_have_matching_org_and_parent(session):
    n = _count(session, """
        MATCH (d:SourceDoc)-[:HAS_CHUNK]->(c:Chunk)
        WHERE d.ready = true AND (
            c.document_id IS NULL
            OR c.document_id <> d.id
            OR c.organization_id IS NULL
            OR c.organization_id <> d.organization_id
        )
        RETURN count(c) AS n
    """)
    assert n == 0, "Chunk 与 SourceDoc 所属组织或文档不一致"


def test_visible_facts_have_real_source_chunks(session):
    n = _count(session, """
        MATCH ()-[r:FACT]->()
        OPTIONAL MATCH (d:SourceDoc {id:r.document_id})
                      -[:HAS_CHUNK]->(c:Chunk {id:r.chunk_id})
        WITH r, d, c
        WHERE d IS NOT NULL AND d.ready = true AND (
            r.id IS NULL
            OR r.organization_id IS NULL
            OR r.organization_id <> d.organization_id
            OR c IS NULL
            OR c.document_id <> d.id
            OR c.organization_id <> d.organization_id
        )
        RETURN count(r) AS n
    """)
    assert n == 0, "已发布 FACT 缺少逐跳来源或组织不一致"


def test_fact_sources_do_not_reference_missing_documents(session):
    n = _count(session, """
        MATCH ()-[r:FACT]->()
        OPTIONAL MATCH (d:SourceDoc {id:r.document_id})
        WITH r,d
        WHERE d IS NULL
        RETURN count(r) AS n
    """)
    assert n == 0, "图中存在没有对应 SourceDoc 的 FACT"

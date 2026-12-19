"""KnowFlow Neo4j 图存储：逐跳 ACL、Chunk 来源验证、组织隔离。

模型：
    (SourceDoc)-[:HAS_CHUNK]->(Chunk)
    (Entity)-[:FACT {id, document_id, chunk_id, organization_id}]->(Entity)

SourceDoc、Chunk、FACT 均绑定 organization_id。缺少组织归属的旧图数据
在授权查询中默认不可见；必须经由可信 PostgreSQL 归属重新建图。
"""

from __future__ import annotations

import hashlib
import unicodedata

from neo4j import GraphDatabase


def entity_key(name: str) -> str:
    """保持与旧版兼容的实体标准化规则。"""
    return "".join(unicodedata.normalize("NFKC", name).split()).casefold()


def fact_id(
    document_id: str,
    chunk_id: str,
    subject: str,
    predicate: str,
    object_name: str,
) -> str:
    raw = "\x1f".join((
        document_id,
        chunk_id,
        entity_key(subject),
        predicate.strip(),
        entity_key(object_name),
    ))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class GraphStoreService:
    """Neo4j 存储和受限查询；禁止使用旧的不带 ACL 的读取方法。"""

    def __init__(
        self,
        *,
        uri: str,
        username: str,
        password: str,
        database: str = "neo4j",
    ):
        self.database = database
        self.driver = GraphDatabase.driver(
            uri, auth=(username, password)
        )

    def initialize(self) -> None:
        self.driver.verify_connectivity()
        statements = (
            "CREATE CONSTRAINT entity_key IF NOT EXISTS "
            "FOR (n:Entity) REQUIRE n.key IS UNIQUE",
            "CREATE CONSTRAINT doc_id IF NOT EXISTS "
            "FOR (n:SourceDoc) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT chunk_id IF NOT EXISTS "
            "FOR (n:Chunk) REQUIRE n.id IS UNIQUE",
            "CREATE CONSTRAINT fact_id IF NOT EXISTS "
            "FOR ()-[r:FACT]-() REQUIRE r.id IS UNIQUE",
            "CREATE INDEX source_doc_org IF NOT EXISTS "
            "FOR (n:SourceDoc) ON (n.organization_id)",
            "CREATE INDEX chunk_doc_org IF NOT EXISTS "
            "FOR (n:Chunk) ON (n.document_id, n.organization_id)",
        )
        with self.driver.session(database=self.database) as session:
            for statement in statements:
                session.run(statement).consume()

    @staticmethod
    def _check_organization(organization_id: str) -> None:
        if not isinstance(organization_id, str) or not organization_id.strip():
            raise PermissionError("Neo4j 操作必须提供可信的组织 ID")

    @classmethod
    def _check_access(
        cls,
        organization_id: str,
        allowed_document_ids: frozenset[str],
    ) -> tuple[str, ...]:
        cls._check_organization(organization_id)
        if (
            not isinstance(allowed_document_ids, frozenset)
            or any(
                not isinstance(value, str) or not value
                for value in allowed_document_ids
            )
        ):
            raise PermissionError("缺少可信文档授权集合")
        return tuple(sorted(allowed_document_ids))

    @staticmethod
    def _remove_document(tx, document_id: str) -> None:
        tx.run(
            "MATCH ()-[r:FACT]->() "
            "WHERE r.document_id=$id DELETE r",
            id=document_id,
        ).consume()
        tx.run(
            "MATCH (c:Chunk {document_id:$id}) DETACH DELETE c",
            id=document_id,
        ).consume()
        tx.run(
            "MATCH (d:SourceDoc {id:$id}) DETACH DELETE d",
            id=document_id,
        ).consume()

    @staticmethod
    def _replace(
        tx,
        document_id: str,
        organization_id: str,
        chunks: list[dict],
        facts: list[dict],
    ) -> None:
        GraphStoreService._remove_document(tx, document_id)

        # Chunk ID 在全图中唯一；若错误地复用其他组织/文档的 ID，
        # 绝不能让 MERGE 抢占别人的 Chunk。
        ids = [row["id"] for row in chunks]
        conflict = tx.run("""
            MATCH (c:Chunk)
            WHERE c.id IN $ids AND (c.document_id IS NULL OR c.document_id <> $id)
            RETURN count(c) AS n
        """, ids=ids, id=document_id).single()
        if conflict is not None and int(conflict["n"]) > 0:
            raise ValueError("检测到其他文档的 Chunk ID 冲突，拒绝覆盖")

        tx.run(
            "MERGE (d:SourceDoc {id:$id}) "
            "SET d.organization_id=$org, d.ready=false",
            id=document_id,
            org=organization_id,
        ).consume()

        tx.run("""
            MATCH (d:SourceDoc {id:$id, organization_id:$org})
            UNWIND $chunks AS row
            MERGE (c:Chunk {id:row.id})
            SET c.document_id=$id,
                c.organization_id=$org,
                c.text=row.text,
                c.source=row.source,
                c.page_number=row.page_number
            MERGE (d)-[:HAS_CHUNK]->(c)
        """,
            id=document_id, org=organization_id,
            chunks=chunks,
        ).consume()

        tx.run("""
            UNWIND $facts AS row
            MERGE (a:Entity {key:row.subject_key})
            ON CREATE SET a.name=row.subject
            MERGE (b:Entity {key:row.object_key})
            ON CREATE SET b.name=row.object
            MERGE (a)-[r:FACT {id:row.id}]->(b)
            SET r.subject=row.subject,
                r.predicate=row.predicate,
                r.object=row.object,
                r.document_id=$id,
                r.organization_id=$org,
                r.chunk_id=row.chunk_id
        """,
            id=document_id, org=organization_id,
            facts=facts,
        ).consume()

    def replace_document(
        self,
        document_id: str,
        chunks: list[dict],
        facts: list[dict],
        *,
        organization_id: str,
    ) -> None:
        """覆盖单文档图谱；入库组织 ID 必须来自 PostgreSQL。"""
        if not isinstance(document_id, str) or not document_id:
            raise ValueError("document_id 不能为空")
        self._check_organization(organization_id)
        if not isinstance(chunks, list) or not isinstance(facts, list):
            raise TypeError("图索引必须提供 Chunk/Fact 列表")

        chunk_ids = {row.get("id") for row in chunks}
        if None in chunk_ids or len(chunk_ids) != len(chunks):
            raise ValueError("Chunk ID 缺失或重复")
        if any(
            row.get("chunk_id") not in chunk_ids
            or not row.get("id")
            or not row.get("predicate")
            or not row.get("subject_key")
            or not row.get("object_key")
            for row in facts
        ):
            raise ValueError("FACT 缺失关系来源，禁止入图")

        with self.driver.session(database=self.database) as session:
            session.execute_write(
                self._replace, document_id, organization_id,
                chunks, facts,
            )

    def set_ready(self, document_id: str, ready: bool) -> None:
        """没有组织归属的历史图谱不能发布为可读。"""
        with self.driver.session(database=self.database) as session:
            def change(tx):
                result = tx.run("""
                    MATCH (d:SourceDoc {id:$id})
                    WHERE d.organization_id IS NOT NULL
                    SET d.ready=$ready
                    RETURN d.id AS id
                """, id=document_id, ready=bool(ready)).single()
                if ready and result is None:
                    raise RuntimeError(
                        "图谱缺少可信组织归属，禁止发布"
                    )
            session.execute_write(change)

    def delete_document(self, document_id: str) -> None:
        with self.driver.session(database=self.database) as session:
            session.execute_write(self._remove_document, document_id)
        # 其他文档可能共用 Entity，保留孤立实体。

    # ============================================================
    # 安全的读取接口：每一跳都检查组织、SourceDoc、FACT 和 Chunk。
    # ============================================================

    def find_paths_authorized(
        self,
        seed_keys: list[str],
        *,
        organization_id: str,
        allowed_document_ids: frozenset[str],
        max_hops: int = 3,
        limit: int = 12,
        relation_sequence: list[str] | None = None,
        strict: bool = False,
    ) -> list[dict]:
        docs = self._check_access(
            organization_id, allowed_document_ids,
        )
        if type(max_hops) is not int or not 1 <= max_hops <= 4:
            raise ValueError("max_hops 必须在 1～4 之间")
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("limit 必须在 1～50 之间")
        if not docs or not seed_keys:
            return []
        if not isinstance(seed_keys, list) or any(
            not isinstance(key, str) or not key for key in seed_keys
        ):
            raise ValueError("无效的图检索起点")

        relations = relation_sequence or []
        if not isinstance(relations, list) or any(
            not isinstance(r, str) for r in relations
        ):
            raise ValueError("关系谓词必须为列表")
        if strict and not relations:
            return []

        # 只有经过白名单验证的 max_hops 才被拼接到 Cypher 结构；
        # 所有用户输入和 ACL 内容均通过查询参数传入。
        cypher = f"""
            MATCH (start:Entity)
            WHERE start.key IN $keys

            MATCH p=(start)-[:FACT*1..{max_hops}]-(other:Entity)

            WHERE ALL(
                r IN relationships(p)
                WHERE r.document_id IN $allowed_document_ids
                  AND r.organization_id = $organization_id
                  AND r.id IS NOT NULL
                  AND r.chunk_id IS NOT NULL
                  AND EXISTS {{
                      MATCH
                        (d:SourceDoc {{id:r.document_id}})
                        -[:HAS_CHUNK]->
                        (c:Chunk {{id:r.chunk_id}})
                      WHERE d.ready = true
                        AND d.organization_id = $organization_id
                        AND c.document_id = d.id
                        AND c.organization_id = $organization_id
                  }}
            )

            WITH p,
                 [r IN relationships(p) | r.predicate] AS predicates

            WHERE NOT $strict OR (
                size(predicates) = size($relations)
                AND ALL(
                    i IN range(0, size($relations)-1)
                    WHERE predicates[i] = $relations[i]
                )
            )

            WITH p, predicates,
                 reduce(
                     score=0,
                     i IN range(0, size(predicates)-1) |
                     score + CASE
                         WHEN i < size($relations)
                           AND predicates[i] = $relations[i] THEN 2
                         WHEN predicates[i] IN $relations THEN 1
                         ELSE 0
                     END
                 ) AS score

            WHERE $strict
               OR size($relations)=0
               OR score > 0

            RETURN length(p) AS hops,
                   score AS match_score,
                   [i IN range(0, length(p)-1) | {{
                       id: relationships(p)[i].id,
                       document_id: relationships(p)[i].document_id,
                       organization_id: relationships(p)[i].organization_id,
                       chunk_id: relationships(p)[i].chunk_id,
                       subject: relationships(p)[i].subject,
                       predicate: relationships(p)[i].predicate,
                       object: relationships(p)[i].object,
                       direction: CASE
                           WHEN startNode(relationships(p)[i]) = nodes(p)[i]
                           THEN 'forward'
                           ELSE 'reverse'
                       END
                   }}] AS edges

            ORDER BY match_score DESC, hops DESC
            LIMIT $limit
        """
        with self.driver.session(database=self.database) as session:
            return [
                record.data()
                for record in session.run(
                    cypher,
                    keys=seed_keys,
                    relations=relations,
                    strict=bool(strict),
                    limit=limit,
                    organization_id=organization_id,
                    allowed_document_ids=docs,
                )
            ]

    def get_chunks_authorized(
        self,
        chunk_ids: list[str],
        *,
        organization_id: str,
        allowed_document_ids: frozenset[str],
    ) -> dict[str, dict]:
        docs = self._check_access(
            organization_id, allowed_document_ids,
        )
        if not docs or not chunk_ids:
            return {}
        if not isinstance(chunk_ids, list) or any(
            not isinstance(cid, str) or not cid
            for cid in chunk_ids
        ):
            raise ValueError("无效的 Chunk ID")

        cypher = """
            MATCH (d:SourceDoc)-[:HAS_CHUNK]->(c:Chunk)
            WHERE d.ready = true
              AND d.id IN $allowed_document_ids
              AND d.organization_id = $organization_id
              AND c.document_id = d.id
              AND c.organization_id = $organization_id
              AND c.id IN $ids
            RETURN c.id AS id,
                   d.id AS document_id,
                   d.organization_id AS organization_id,
                   c.source AS source,
                   c.page_number AS page_number,
                   c.text AS text
        """
        with self.driver.session(database=self.database) as session:
            records = session.run(
                cypher,
                ids=list(dict.fromkeys(chunk_ids)),
                organization_id=organization_id,
                allowed_document_ids=docs,
            )
            return {
                record["id"]: record.data()
                for record in records
            }

    def list_predicates_authorized(
        self,
        *,
        organization_id: str,
        allowed_document_ids: frozenset[str],
        limit: int = 100,
    ) -> list[str]:
        docs = self._check_access(
            organization_id, allowed_document_ids,
        )
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("limit 必须在 1～200 之间")
        if not docs:
            return []

        cypher = """
            MATCH ()-[r:FACT]->()
            MATCH (d:SourceDoc {id:r.document_id})
                 -[:HAS_CHUNK]->(c:Chunk {id:r.chunk_id})
            WHERE d.ready = true
              AND d.id IN $allowed_document_ids
              AND d.organization_id = $organization_id
              AND r.organization_id = $organization_id
              AND c.document_id = d.id
              AND c.organization_id = $organization_id
            RETURN r.predicate AS predicate,
                   count(*) AS frequency
            ORDER BY frequency DESC, predicate ASC
            LIMIT $limit
        """
        with self.driver.session(database=self.database) as session:
            records = session.run(
                cypher,
                allowed_document_ids=docs,
                organization_id=organization_id,
                limit=limit,
            )
            return [
                record["predicate"]
                for record in records
                if record["predicate"]
            ]

    def verify_relation_evidence(self, hop, evidence) -> bool:
        """关系 → Chunk → SourceDoc 的真实来源核验，不信任返回文本。

        前置的 GraphEvidenceACLService 已核对 evidence 的 document_id
        属于当前 scope；这里只进行与图数据的严格关联验证。
        """
        self._check_organization(evidence.organization_id)
        cypher = """
            MATCH (a:Entity)-[r:FACT {id:$relation_id}]->(b:Entity)
            MATCH (d:SourceDoc {id:$document_id})
                  -[:HAS_CHUNK]->(c:Chunk {id:$chunk_id})
            WHERE d.ready = true
              AND d.organization_id = $organization_id
              AND c.organization_id = $organization_id
              AND c.document_id = d.id
              AND r.organization_id = $organization_id
              AND r.document_id = d.id
              AND r.chunk_id = c.id
              AND r.subject = $subject
              AND r.predicate = $predicate
              AND r.object = $object
              AND a.key = $subject_key
              AND b.key = $object_key
              AND c.text = $text
            RETURN count(r) > 0 AS verified
        """
        with self.driver.session(database=self.database) as session:
            record = session.run(
                cypher,
                relation_id=hop.relation_id,
                document_id=evidence.document_id,
                chunk_id=evidence.chunk_id,
                organization_id=evidence.organization_id,
                subject=hop.subject,
                predicate=hop.predicate,
                object=hop.object,
                subject_key=entity_key(hop.subject),
                object_key=entity_key(hop.object),
                text=evidence.text,
            ).single()
            return bool(record and record["verified"] is True)

    # 旧的全局查询方法保留名称，但禁止执行任何不带 ACL 的读取。
    def find_paths(self, *args, **kwargs):
        raise PermissionError(
            "禁止无 ACL 的 GraphStore.find_paths()，"
            "请使用 find_paths_authorized()"
        )

    def get_chunks(self, *args, **kwargs):
        raise PermissionError(
            "禁止无 ACL 的 GraphStore.get_chunks()，"
            "请使用 get_chunks_authorized()"
        )

    def list_predicates(self, *args, **kwargs):
        raise PermissionError(
            "禁止无 ACL 的 GraphStore.list_predicates()，"
            "请使用 list_predicates_authorized()"
        )

    def close(self) -> None:
        self.driver.close()

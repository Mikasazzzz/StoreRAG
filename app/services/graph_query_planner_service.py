
"""将自然语言问题变成受控的 Neo4j 路径查询计划。"""

import json
import logging
import unicodedata
from dataclasses import dataclass

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from app.services.graph_store_service import entity_key
from app.services.retrieval_acl_service import (
    RetrievalScope,
    require_retrieval_scope,
)
from app.services.knowledge_extraction_service import parse_object

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GraphQueryPlan:
    anchors: list[str]
    relations: list[str]
    target_hint: str = ""


class GraphQueryPlannerService:
    def __init__(self, store, llm):
        self.store = store

        prompt = ChatPromptTemplate.from_messages([
            (
                "system",
                "你是 KnowFlow 图查询规划器。"
                "只能从用户问题中提取明确出现的起点实体，"
                "不能猜测未知中间实体。"
                "根据问题要求，将关系安排成从起点出发的有序链。"
                "relations 中的每个字符串必须与提供的 Neo4j "
                "关系谓词列表完全一致；"
                "如果无法确定关系顺序，就输出空列表，不要编造谓词。"
                "target_hint 是最终想找的实体类型（如大学、城市），"
                "不参与数据库硬过滤。"
                "最多规划 {max_hops} 条关系。"
                '只输出 JSON：{{"anchors":["KnowFlow"],'
                '"relations":["开发方","CTO","毕业于"],'
                '"target_hint":"大学"}}。',
            ),
            (
                "human",
                "原问题：{question}\n"
                "Neo4j 已存在的关系谓词（只允许从中选择）：\n"
                "{vocabulary}",
            ),
        ])

        self.chain = prompt | llm | StrOutputParser()

    def plan(
        self,
        question: str,
        max_hops: int,
        *,
        scope: RetrievalScope | None = None,
    ) -> GraphQueryPlan:
        """关系词表必须仅来自当前组织内的授权文档。"""

        allowed = require_retrieval_scope(scope)
        if type(max_hops) is not int or not 1 <= max_hops <= 4:
            raise ValueError("max_hops 必须在 1～4 之间")

        if not allowed:
            return GraphQueryPlan(anchors=[], relations=[])

        vocab = self.store.list_predicates_authorized(
            organization_id=scope.organization_id,
            allowed_document_ids=allowed,
            limit=100,
        )
        if not vocab:
            return GraphQueryPlan(anchors=[], relations=[])

        try:
            raw = self.chain.invoke({
                "question": question,
                "max_hops": max_hops,
                "vocabulary": json.dumps(
                    vocab, ensure_ascii=False
                ),
            })

            data = parse_object(raw)

        except Exception:
            logger.exception(
                "图查询规划失败，拒绝猜测起点实体"
            )
            return GraphQueryPlan(
                anchors=[],
                relations=[],
            )

        raw_anchors = data.get("anchors", [])
        raw_relations = data.get("relations", [])

        if (
            not isinstance(raw_anchors, list)
            or not isinstance(raw_relations, list)
        ):
            return GraphQueryPlan(
                anchors=[],
                relations=[],
            )

        normalized_question = unicodedata.normalize(
            "NFKC", question
        ).casefold()

        anchors = []

        for value in raw_anchors[:3]:
            if not isinstance(value, str):
                continue

            name = unicodedata.normalize(
                "NFKC", value
            ).strip()

            key = entity_key(name)

            # 起点必须来自用户原问题。
            if (
                len(key) >= 2
                and name.casefold() in normalized_question
                and key not in anchors
            ):
                anchors.append(key)

        # 严格校验关系名称，不能使用不存在的关系。
        relations = []
        invalid = False

        for value in raw_relations:
            if (
                not isinstance(value, str)
                or value not in vocab
            ):
                invalid = True
                break

            relations.append(value)

        if invalid or len(relations) > max_hops:
            relations = []

        target_hint = data.get("target_hint", "")

        if not isinstance(target_hint, str):
            target_hint = ""

        return GraphQueryPlan(
            anchors=anchors,
            relations=relations,
            target_hint=target_hint.strip()[:40],
        )
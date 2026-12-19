
"""KnowFlow 自动检索策略路由：Hybrid 或 Neo4j Graph。"""

import logging
import re
from dataclasses import dataclass
from typing import Literal

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

logger = logging.getLogger(__name__)

RetrievalMode = Literal["auto", "hybrid", "graph"]
RetrievalRoute = Literal["hybrid", "graph"]


@dataclass(frozen=True)
class RetrievalRouteDecision:
    route: RetrievalRoute
    method: Literal["manual", "llm", "fallback"]
    reason: str


class RetrievalRouterService:

    def __init__(self, llm):

        prompt = ChatPromptTemplate.from_messages([
            (
                "system",
                "你是 KnowFlow 企业知识库的检索策略路由器。"
                "根据用户问题选择 graph 或 hybrid。"
                "\n\n"
                "graph：需要连接多个实体关系，"
                "才能找到最终答案的问题。"
                "例如：开发某项目的公司的 CTO 毕业于哪里？"
                "或者：与张三在同一项目工作的员工有哪些？"
                "\n\n"
                "hybrid：普通事实查找、定义解释、技术原理、"
                "方法介绍、文档总结、优缺点比较、语义归纳。"
                "例如：Redis 持久化方式有什么区别？"
                "\n\n"
                "不要因为问题包含两个名词就选择 graph。"
                "不要因为问题比较长就选择 graph。"
                "只有明显需要跨实体关系链时才选择 graph。"
                "无法判断时选择 hybrid。"
                "只能输出一个标签：graph 或 hybrid。"
                "不要解释，不要输出 JSON。",
            ),
            ("human", "用户问题：{question}"),
        ])

        self.chain = prompt | llm | StrOutputParser()

    @staticmethod
    def _parse_route(raw: str) -> RetrievalRoute | None:
        text = re.sub(
            r"<think>.*?</think>",
            "",
            str(raw),
            flags=re.I | re.S,
        ).strip().strip("`'\" \n")

        value = text.lower()

        if value in ("graph", "hybrid"):
            return value

        return None

    def route(
        self,
        question: str,
        *,
        mode: RetrievalMode = "auto",
        graph_available: bool = False,
        force_graph: bool = False,
    ) -> RetrievalRouteDecision:

        if mode not in ("auto", "hybrid", "graph"):
            raise ValueError("不支持的检索模式")

        # 兼容原有 use_multi_hop=True。
        # 旧参数具有最高优先级，始终强制 Graph。
        if force_graph:
            mode = "graph"

        # 明确强制 Graph，不进行 LLM 判断。
        if mode == "graph":

            if not graph_available:
                raise ValueError(
                    "要求使用 Graph 检索，但 Neo4j 检索服务未启用"
                )

            return RetrievalRouteDecision(
                route="graph",
                method="manual",
                reason="用户明确指定图数据库检索",
            )

        # 明确强制 Hybrid，不进行 LLM 判断。
        if mode == "hybrid":
            return RetrievalRouteDecision(
                route="hybrid",
                method="manual",
                reason="用户明确指定普通混合检索",
            )

        # 自动模式，但没有配置 Neo4j。
        if not graph_available:
            return RetrievalRouteDecision(
                route="hybrid",
                method="fallback",
                reason="Neo4j 未配置，自动使用 Hybrid",
            )

        # 自动模式：调用 LLM 选择检索方式。
        try:
            raw = self.chain.invoke({
                "question": question,
            })

            selected = self._parse_route(raw)

            if selected is None:
                return RetrievalRouteDecision(
                    route="hybrid",
                    method="fallback",
                    reason="模型输出无法识别，安全回退 Hybrid",
                )

            return RetrievalRouteDecision(
                route=selected,
                method="llm",
                reason=(
                    "模型判断需要实体关系检索"
                    if selected == "graph"
                    else "模型判断适合语义与关键词检索"
                ),
            )

        except Exception:
            logger.exception(
                "自动检索路由失败，回退 Hybrid"
            )

            return RetrievalRouteDecision(
                route="hybrid",
                method="fallback",
                reason="检索路由模型调用失败，使用 Hybrid",
            )
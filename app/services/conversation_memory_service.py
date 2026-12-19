"""多轮会话记忆、按轮次压缩和独立检索问题改写。"""

import json
import logging
import re
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock
from time import time
from typing import Callable
from uuid import uuid4
from zlib import crc32

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from app.services.query_utils import (
    is_greeting,
    is_short_followup,
)


logger = logging.getLogger(__name__)

CONVERSATION_ID_PATTERN = re.compile(
    r"^[A-Fa-f0-9-]{8,64}$"
)


class ConversationCompressionError(RuntimeError):
    """无法在不直接丢弃历史原文的情况下完成摘要压缩。"""


@dataclass(frozen=True)
class PreparedConversation:
    conversation_id: str
    search_query: str
    context_text: str
    summary: str
    recent_turns: list[dict]


class ConversationMemoryService:
    KEY_PREFIX = "rag:conversation:v1:"

    def __init__(
        self,
        cache_service,
        llm,
        *,
        enabled: bool = True,
        ttl_seconds: int = 86400,
        max_turns: int = 6,
        keep_recent_turns: int = 4,
        max_tokens: int = 4000,
        summary_max_chars: int = 1500,
        token_counter: Callable[[str], int] | None = None,
        lock_timeout_seconds: int = 300,
        lock_wait_seconds: int = 20,
    ):
        if ttl_seconds < 1:
            raise ValueError(
                "CONVERSATION_TTL_SECONDS 必须大于 0"
            )

        if max_turns < 1:
            raise ValueError(
                "CONVERSATION_MAX_TURNS 必须大于 0"
            )

        if (
            keep_recent_turns < 0
            or keep_recent_turns >= max_turns
        ):
            raise ValueError(
                "CONVERSATION_KEEP_RECENT_TURNS "
                "必须在 [0, max_turns) 内"
            )

        if max_tokens < 1:
            raise ValueError(
                "CONVERSATION_MAX_TOKENS 必须大于 0"
            )

        if summary_max_chars < 1:
            raise ValueError(
                "CONVERSATION_SUMMARY_MAX_CHARS 必须大于 0"
            )

        if lock_timeout_seconds < 1 or lock_wait_seconds < 0:
            raise ValueError("Redis 锁的超时设置无效")

        self.cache_service = cache_service
        self.llm = llm
        self.enabled = enabled

        self.ttl_seconds = ttl_seconds
        self.max_turns = max_turns
        self.keep_recent_turns = keep_recent_turns
        self.max_tokens = max_tokens
        self.summary_max_chars = summary_max_chars

        # 默认沿用原来的 Token 估算方法。
        # 如果传入真实 tokenizer，则使用真实计数。
        self._count_tokens = (
            token_counter or self._estimate_tokens
        )

        self.lock_timeout_seconds = lock_timeout_seconds
        self.lock_wait_seconds = lock_wait_seconds

        self._local_store: dict[str, dict] = {}

        # 单进程分片锁
        self._conversation_locks = [
            Lock() for _ in range(64)
        ]

        # 多轮检索问题改写
        self.rewrite_prompt = ChatPromptTemplate.from_messages([
            (
                "system",
                "你是多轮知识库检索问题改写器。"
                "根据历史对话把当前问题改写成一个"
                "独立、完整、适合检索的问题。"
                "保留实体、数字和条件，不回答问题。"
                "只输出改写后的检索问题。",
            ),
            (
                "human",
                "历史对话：\n{history}\n\n"
                "当前问题：{question}",
            ),
        ])

        # 增量摘要 Prompt
        self.summary_prompt = ChatPromptTemplate.from_messages([
            (
                "system",
                "你负责增量压缩企业知识库对话历史。"
                "必须结合已有摘要与待压缩对话，"
                "保留用户目标、实体、时间、限制条件、"
                "已确认事实和待解决问题。"
                "不要编造事实。"
                "合并重复信息，输出不超过 "
                "{max_chars} 个字符的中文摘要。",
            ),
            (
                "human",
                "已有摘要：\n{summary}\n\n"
                "待压缩历史：\n{history}",
            ),
        ])

        # 摘要过长时，进行二次语义压缩
        self.shorten_prompt = ChatPromptTemplate.from_messages([
            (
                "system",
                "请进一步精简下列会话摘要，"
                "不要机械截断。"
                "优先保留用户目标、实体、时间、约束、"
                "已确认事实和未解决问题。"
                "删除重复和不重要的表述，"
                "不能编造事实。"
                "输出不超过 {max_chars} 个字符的摘要，"
                "尽可能减少 Token。",
            ),
            (
                "human",
                "待精简摘要：\n{summary}",
            ),
        ])

        self.rewrite_chain = (
            self.rewrite_prompt
            | llm
            | StrOutputParser()
        )

        self.summary_chain = (
            self.summary_prompt
            | llm
            | StrOutputParser()
        )

        self.shorten_chain = (
            self.shorten_prompt
            | llm
            | StrOutputParser()
        )

    # ==================================================
    # 会话 ID
    # ==================================================

    @staticmethod
    def new_conversation_id() -> str:
        return uuid4().hex

    @staticmethod
    def normalize_conversation_id(
        conversation_id: str | None,
    ) -> str:
        if not conversation_id:
            return ConversationMemoryService.new_conversation_id()

        normalized = conversation_id.strip()

        if not CONVERSATION_ID_PATTERN.fullmatch(normalized):
            raise ValueError("conversation_id 格式无效")

        return normalized

    # ==================================================
    # 准备多轮上下文
    # ==================================================

    def prepare_context(
        self,
        conversation_id: str | None,
        question: str,
    ) -> PreparedConversation:
        """读取历史、检查预算并改写当前问题。"""

        normalized_id = self.normalize_conversation_id(
            conversation_id
        )

        if not self.enabled:
            return PreparedConversation(
                conversation_id=normalized_id,
                search_query=question,
                context_text="",
                summary="",
                recent_turns=[],
            )

        # 读取历史时也检查预算。
        # 这样可以兼容旧版本留下的超长记录。
        with self._conversation_lock(normalized_id):

            record = self._load(normalized_id)

            summary, turns = self._compact_record(
                record.get("summary", ""),
                list(record.get("turns", [])),
            )

            # 如果压缩改变了记录，则更新 Redis
            if (
                summary != record.get("summary", "")
                or turns != record.get("turns", [])
            ):
                self._save(normalized_id, {
                    "summary": summary,
                    "turns": turns,
                    "updated_at": time(),
                })

            context_text = self._format_context(
                summary,
                turns,
            )

        search_query = question

        # 问候不需要检索，跳过改写可以直接由意图路由回复。
        # 短追问优先复用上一轮的有效问题，避免为“啥/继续/不太理解”
        # 再调用一次大模型改写；真正需要消解指代的长问句才改写。
        if context_text:
            if is_greeting(question):
                search_query = question
            elif is_short_followup(question):
                previous_query = self._last_substantive_question(
                    turns
                )
                search_query = (
                    previous_query
                    or self._rewrite_query(
                        question,
                        context_text,
                    )
                )
            else:
                search_query = self._rewrite_query(
                    question,
                    context_text,
                )

        return PreparedConversation(
            conversation_id=normalized_id,
            search_query=search_query,
            context_text=context_text,
            summary=summary,
            recent_turns=list(turns),
        )

    @staticmethod
    def _last_substantive_question(
        turns: list[dict],
    ) -> str:
        """找到最近一条不是问候或短追问的用户问题。"""

        for turn in reversed(turns):
            value = str(turn.get("user", "")).strip()
            if (
                value
                and not is_greeting(value)
                and not is_short_followup(value)
            ):
                return value
        return ""

    def _rewrite_query(
        self,
        question: str,
        context_text: str,
    ) -> str:
        """调用 LLM 把追问改写为独立检索问题，失败时保留原问题。"""

        try:
            rewritten = self.rewrite_chain.invoke({
                "history": context_text,
                "question": question,
            })

            rewritten = self._normalize_rewritten_query(
                rewritten
            )

            if rewritten:
                return rewritten

        except Exception:
            logger.warning(
                "多轮问题改写失败，使用原问题",
                exc_info=True,
            )

        return question

    # ==================================================
    # 保存一轮完整问答
    # ==================================================

    def append_turn(
        self,
        conversation_id: str,
        question: str,
        answer: str,
    ) -> None:
        """追加一轮问答，并根据轮数和 Token 预算压缩。"""

        if not self.enabled:
            return

        normalized_id = self.normalize_conversation_id(
            conversation_id
        )

        # 同一 conversation_id 的修改操作必须串行执行
        with self._conversation_lock(normalized_id):

            record = self._load(normalized_id)

            summary = record.get("summary", "")

            turns = list(record.get("turns", [])) + [{
                "user": question,
                "assistant": answer,
            }]

            # 先保存完整原文。
            # 如果后续 LLM 压缩失败，也不会直接丢失对话。
            self._save(normalized_id, {
                "summary": summary,
                "turns": turns,
                "updated_at": time(),
            })

            # 按完整轮次执行压缩
            summary, turns = self._compact_record(
                summary,
                turns,
            )

            # 保存压缩后的会话状态
            self._save(normalized_id, {
                "summary": summary,
                "turns": turns,
                "updated_at": time(),
            })

    # ==================================================
    # 核心：上下文压缩
    # ==================================================

    def _compact_record(
        self,
        summary: str,
        turns: list[dict],
    ) -> tuple[str, list[dict]]:
        """
        压缩规则：

        1. 超过最大轮数时，压缩旧轮次。
        2. 未超过最大轮数但 Token 超限时，
           至少压缩最旧的一整轮。
        3. 每次压缩后重新检查预算。
        4. 不直接删除任意字符片段。
        """

        # 先检查旧摘要是否已经超出限制
        if summary and not self._summary_fits(summary):
            summary = self._shorten_summary(summary)

        # 使用未经截断的完整上下文判断是否超限
        while (
            len(turns) > self.max_turns
            or
            self._count_tokens(
                self._format_context(summary, turns)
            ) > self.max_tokens
        ):

            if turns:

                if len(turns) > self.max_turns:
                    # 例如有 7 轮、希望保留最近 4 轮：
                    # 一次压缩最旧的 3 轮。
                    to_compress = max(
                        1,
                        len(turns) - self.keep_recent_turns,
                    )

                else:
                    # 未满 6 轮，但 Token 超限。
                    # 从最旧的完整一轮开始压缩。
                    to_compress = 1

                older_turns = turns[:to_compress]

                # LLM 将旧轮次合并进摘要
                summary = self._compress_summary(
                    summary,
                    older_turns,
                )

                # 只移除已经摘要化的完整轮次
                turns = turns[to_compress:]

            else:
                # 所有完整轮次都已经压缩。
                # 如果仍然超预算，只能进一步精简摘要。
                summary = self._shorten_summary(summary)

                if (
                    self._count_tokens(
                        self._format_context(summary, [])
                    ) > self.max_tokens
                ):
                    raise ConversationCompressionError(
                        "摘要无法压缩到 Token 预算以内"
                    )

        return summary, turns

    # ==================================================
    # 增量摘要
    # ==================================================

    def _compress_summary(
        self,
        previous_summary: str,
        older_turns: list[dict],
    ) -> str:
        """将完整旧轮次与已有摘要合并。"""

        history = self._format_turns(older_turns)

        if not history:
            return previous_summary

        try:
            summary = self.summary_chain.invoke({
                "summary": previous_summary or "无",
                "history": history,
                "max_chars": self.summary_max_chars,
            }).strip()

        except Exception as exc:
            raise ConversationCompressionError(
                "LLM 历史摘要失败，完整原文已保留"
            ) from exc

        if not summary:
            raise ConversationCompressionError(
                "LLM 返回空摘要，完整原文已保留"
            )

        # 检查摘要长度，必要时二次压缩
        return self._shorten_summary(summary)

    # ==================================================
    # 检查摘要预算
    # ==================================================

    def _summary_fits(self, summary: str) -> bool:
        """检查摘要字符数和 Token 预算。"""

        return (
            len(summary) <= self.summary_max_chars
            and
            self._count_tokens(
                self._format_context(summary, [])
            ) <= self.max_tokens
        )

    # ==================================================
    # 摘要二次压缩
    # ==================================================

    def _shorten_summary(self, summary: str) -> str:
        """
        摘要超限时，继续使用 LLM 精简。
        不使用 summary[-1500:] 这样的机械截断。
        """

        if self._summary_fits(summary):
            return summary

        candidate = summary

        # 最多尝试三次语义精简
        for _ in range(3):

            try:
                revised = self.shorten_chain.invoke({
                    "summary": candidate,
                    "max_chars": self.summary_max_chars,
                }).strip()

            except Exception as exc:
                raise ConversationCompressionError(
                    "LLM 二次摘要失败"
                ) from exc

            if not revised:
                raise ConversationCompressionError(
                    "LLM 二次摘要返回空内容"
                )

            candidate = revised

            if self._summary_fits(candidate):
                return candidate

        # 无法压缩时明确报错，不直接丢弃摘要前半部分
        raise ConversationCompressionError(
            "摘要三次精简后仍超出预算；"
            "没有直接丢弃原文"
        )

    # ==================================================
    # 检索问题规范化
    # ==================================================

    @staticmethod
    def _normalize_rewritten_query(
        raw_query: str,
    ) -> str:

        query = ""

        for line in str(raw_query).splitlines():
            candidate = line.strip()

            if candidate:
                query = candidate
                break

        for prefix in (
            "改写后的检索问题：",
            "改写后的查询：",
            "检索问题：",
            "查询：",
        ):
            if query.startswith(prefix):
                query = query[len(prefix):].strip()
                break

        return query.strip(" \t\"'“”‘’")[:1000]

    # ==================================================
    # 格式化历史
    # ==================================================

    @staticmethod
    def _format_turns(
        turns: list[dict],
    ) -> str:

        parts = []

        for turn in turns:
            parts.append(f"用户：{turn['user']}")
            parts.append(f"助手：{turn['assistant']}")

        return "\n".join(parts)

    def _format_context(
        self,
        summary: str,
        turns: list[dict],
    ) -> str:
        """
        只负责拼接上下文。

        不再根据字符位置直接截断。
        """

        parts = []

        if summary:
            parts.append(
                f"历史摘要：\n{summary}"
            )

        if turns:
            parts.append(
                f"最近对话：\n{self._format_turns(turns)}"
            )

        return "\n\n".join(parts)

    # ==================================================
    # Token 估算
    # ==================================================

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """
        沿用原项目的中英文 Token 估算方式。

        如需精确计数，可在初始化时传入
        与实际模型匹配的 token_counter。
        """

        cjk_count = sum(
            1 for char in text
            if "\u4e00" <= char <= "\u9fff"
        )

        other_count = max(
            0,
            len(text) - cjk_count,
        )

        return cjk_count + (other_count + 3) // 4

    # ==================================================
    # Redis Key
    # ==================================================

    def _key(self, conversation_id: str) -> str:
        return f"{self.KEY_PREFIX}{conversation_id}"

    def _redis_client(self):
        return getattr(
            self.cache_service,
            "client",
            None,
        )

    # ==================================================
    # 单进程锁
    # ==================================================

    def _lock_for(
        self,
        conversation_id: str,
    ) -> Lock:

        slot = (
            crc32(conversation_id.encode("utf-8"))
            % len(self._conversation_locks)
        )

        return self._conversation_locks[slot]

    # ==================================================
    # Redis 分布式锁
    # ==================================================

    @contextmanager
    def _conversation_lock(self, conversation_id: str):
        """
        单进程使用分片锁。

        如果配置了 Redis，再获取 Redis 分布式锁，
        避免多个 Worker 同时修改同一会话。
        """

        with self._lock_for(conversation_id):

            client = self._redis_client()

            if client is None:
                yield

            else:
                # 锁租期应长于最长的摘要调用时间
                distributed_lock = client.lock(
                    f"{self._key(conversation_id)}:lock",
                    timeout=self.lock_timeout_seconds,
                    blocking_timeout=self.lock_wait_seconds,
                )

                with distributed_lock:
                    yield

    # ==================================================
    # 加载会话
    # ==================================================

    def _load(self, conversation_id: str) -> dict:

        client = self._redis_client()

        if client is not None:

            # 已配置 Redis 时，以 Redis 为权威数据源。
            # 连接故障不静默退回本地，避免多 Worker 状态分叉。
            value = client.get(
                self._key(conversation_id)
            )

            if value is not None:
                return json.loads(value)

            return {
                "summary": "",
                "turns": [],
                "updated_at": time(),
            }

        # Redis 未配置时，使用进程内存储
        record = self._local_store.get(
            conversation_id
        )

        if (
            record
            and time() - record["updated_at"]
            <= self.ttl_seconds
        ):
            return {
                "summary": record.get("summary", ""),
                "turns": list(
                    record.get("turns", [])
                ),
                "updated_at": record["updated_at"],
            }

        return {
            "summary": "",
            "turns": [],
            "updated_at": time(),
        }

    # ==================================================
    # 保存会话
    # ==================================================

    def _save(
        self,
        conversation_id: str,
        record: dict,
    ) -> None:

        client = self._redis_client()

        if client is not None:

            # Redis 写入失败则抛出异常，
            # 不让上层误以为会话状态已保存成功。
            client.set(
                self._key(conversation_id),
                json.dumps(
                    record,
                    ensure_ascii=False,
                ),
                ex=self.ttl_seconds,
            )

        self._local_store[conversation_id] = record
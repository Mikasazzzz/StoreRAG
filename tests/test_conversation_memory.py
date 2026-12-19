"""多轮会话记忆与上下文压缩测试。"""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda

from app.api.basic_rag import router as basic_router
from app.security.dependencies import get_current_principal
from app.security.policies import Principal, Role
from app.services.cache_service import CacheService
from app.services.conversation_memory_service import (
    ConversationMemoryService,
)
from tests.fakes import make_scope


def memory_llm(prompt_value):
    system = prompt_value.to_messages()[0].content
    if "多轮知识库检索问题改写器" in system:
        return "Redis RDB 和 AOF 应该怎么选择"
    if "压缩企业知识库对话历史" in system:
        return "用户正在比较 Redis RDB 和 AOF。"
    return "ok"


def build_memory(**kwargs):
    return ConversationMemoryService(
        cache_service=CacheService(redis_url=None),
        llm=RunnableLambda(memory_llm),
        **kwargs,
    )


def test_prepare_rewrites_followup_with_conversation_context():
    memory = build_memory()
    prepared = memory.prepare_context(
        conversation_id=None,
        question="RDB 和 AOF 有什么区别？",
    )
    memory.append_turn(
        prepared.conversation_id,
        "RDB 和 AOF 有什么区别？",
        "RDB 是快照，AOF 记录写操作。",
    )

    followup = memory.prepare_context(
        prepared.conversation_id,
        "它们应该怎么选择？",
    )

    assert followup.search_query == (
        "Redis RDB 和 AOF 应该怎么选择"
    )
    assert "RDB 和 AOF" in followup.context_text


def test_old_turns_are_summarized_and_recent_turns_kept():
    memory = build_memory(
        max_turns=3,
        keep_recent_turns=1,
        max_tokens=10000,
        summary_max_chars=500,
    )
    conversation_id = memory.new_conversation_id()

    for index in range(4):
        memory.append_turn(
            conversation_id,
            f"问题 {index}",
            f"回答 {index}",
        )

    record = memory._load(conversation_id)
    assert record["summary"]
    assert len(record["turns"]) == 1
    assert record["turns"][0]["user"] == "问题 3"


def test_greeting_with_history_skips_rewrite():
    def unexpected_llm(_prompt):
        raise AssertionError("问候不应触发放大模型改写")

    memory = ConversationMemoryService(
        cache_service=CacheService(redis_url=None),
        llm=RunnableLambda(unexpected_llm),
    )
    conversation_id = memory.new_conversation_id()
    memory.append_turn(
        conversation_id,
        "Redis 持久化的方式",
        "Redis 主要有 RDB 和 AOF 两种持久化方式。",
    )

    prepared = memory.prepare_context(
        conversation_id,
        "你好",
    )

    assert prepared.search_query == "你好"
    assert "Redis 持久化的方式" in prepared.context_text


def test_short_followup_reuses_previous_question_without_rewrite():
    def unexpected_llm(_prompt):
        raise AssertionError("短追问不应触发放大模型改写")

    memory = ConversationMemoryService(
        cache_service=CacheService(redis_url=None),
        llm=RunnableLambda(unexpected_llm),
    )
    conversation_id = memory.new_conversation_id()
    memory.append_turn(
        conversation_id,
        "Redis 持久化的方式",
        "Redis 主要有 RDB 和 AOF 两种持久化方式。",
    )

    prepared = memory.prepare_context(
        conversation_id,
        "啥",
    )

    assert prepared.search_query == "Redis 持久化的方式"
    assert prepared.context_text


def test_invalid_conversation_id_has_clear_error():
    memory = build_memory()

    try:
        memory.prepare_context("../other-user", "问题")
    except ValueError as exc:
        assert "conversation_id" in str(exc)
    else:
        raise AssertionError("非法 conversation_id 必须报错")


def test_invalid_conversation_budget_has_clear_error():
    try:
        build_memory(
            max_turns=2,
            keep_recent_turns=2,
        )
    except ValueError as exc:
        assert "KEEP_RECENT_TURNS" in str(exc)
    else:
        raise AssertionError("近期轮次不能大于等于总轮次")


def test_rewrite_output_is_reduced_to_one_clean_query():
    memory = ConversationMemoryService(
        cache_service=CacheService(redis_url=None),
        llm=RunnableLambda(
            lambda _prompt: (
                "检索问题： “Redis AOF 如何配置？”\n"
                "解释：这里不应该进入检索。"
            )
        ),
    )
    conversation_id = memory.new_conversation_id()
    memory.append_turn(
        conversation_id,
        "RDB 和 AOF 有什么区别？",
        "RDB 是快照，AOF 记录写操作。",
    )

    prepared = memory.prepare_context(
        conversation_id,
        "它应该怎么配置？",
    )

    assert prepared.search_query == "Redis AOF 如何配置？"


class FakeRAGService:
    def __init__(self):
        self.calls = []

    def ask_with_sources(
        self,
        question,
        *,
        retrieval_query=None,
        conversation_context="",
        **kwargs,
    ):
        self.calls.append({
            "question": question,
            "retrieval_query": retrieval_query,
            "conversation_context": conversation_context,
        })
        return {
            "answer": f"answer for {question}",
            "sources": [],
            "retrieval": {
                "strategy": "dense",
                "dense_k": 3,
                "bm25_k": 0,
                "top_k": 3,
                "rrf_k": 0,
                "rerank": False,
                "index_version": "v1",
                "cached": False,
            },
        }


def test_basic_api_reuses_conversation_id_and_rewrites_followup(
    monkeypatch,
):
    rag_service = FakeRAGService()
    memory = build_memory()
    app = FastAPI()
    app.state.rag_service = rag_service
    app.state.conversation_memory_service = memory
    app.include_router(basic_router)
    app.dependency_overrides[get_current_principal] = (
        lambda: Principal(
            user_id="test-user",
            organization_id="org-test",
            role=Role.VIEWER,
        )
    )
    monkeypatch.setattr(
        "app.api.basic_rag.build_retrieval_scope",
        lambda _db, _principal: make_scope("doc-1"),
    )
    monkeypatch.setattr(
        "app.api.basic_rag.verify_scope_unchanged",
        lambda *_args: None,
    )

    with TestClient(app) as client:
        first = client.post(
            "/api/v1/basic-rag",
            json={"question": "RDB 和 AOF 有什么区别？"},
        )
        conversation_id = first.json()["metadata"][
            "conversation_id"
        ]
        second = client.post(
            "/api/v1/basic-rag",
            json={
                "question": "它们应该怎么选择？",
                "conversation_id": conversation_id,
            },
        )

    assert first.status_code == 200
    assert second.status_code == 200
    assert (
        second.json()["metadata"]["conversation_id"]
        == conversation_id
    )
    assert rag_service.calls[1]["retrieval_query"] == (
        "Redis RDB 和 AOF 应该怎么选择"
    )
    assert second.json()["metadata"]["search_query"] == (
        "Redis RDB 和 AOF 应该怎么选择"
    )
    assert "RDB 和 AOF" in (
        rag_service.calls[1]["conversation_context"]
    )

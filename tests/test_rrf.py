
"""测试 KnowFlow 实际使用的 RRF 融合逻辑。"""

import pytest
from unittest.mock import Mock

from langchain_core.documents import Document

from app.services.bm25_service import BM25Result
from app.services.hybrid_search_service import HybridSearchService
from app.services.rrf_utils import rrf_contribution


def make_doc(doc_id: str, text: str = "测试文档"):
    """生成带唯一 chunk_id 的测试文档。"""
    return Document(
        page_content=text,
        metadata={
            "chunk_id": doc_id,
            "corpus_id": doc_id,
        },
    )


@pytest.fixture
def service():
    """创建轻量测试实例，不加载 FAISS、BM25 模型。"""
    return HybridSearchService(
        faiss_service=Mock(),
        bm25_service=Mock(),
        reranker_service=Mock(),
        cache_service=None,
    )


def fuse(service, dense_ids, bm25_ids, rrf_k=60):
    """模拟两路检索结果，调用真实 RRF 融合函数。"""

    dense_results = [
        (make_doc(doc_id), float(index))
        for index, doc_id in enumerate(dense_ids, 1)
    ]

    bm25_results = [
        BM25Result(
            document=make_doc(doc_id),
            score=float(100 - index),
            rank=index,
        )
        for index, doc_id in enumerate(bm25_ids, 1)
    ]

    return service._rrf_fuse(
        dense_results=dense_results,
        bm25_results=bm25_results,
        rrf_k=rrf_k,
    )


def ids(results):
    return [
        str(item.document.metadata["chunk_id"])
        for item in results
    ]


def test_rrf_contribution():
    """验证 RRF 数学公式。"""

    assert rrf_contribution(1, 60) == pytest.approx(
        1 / 61
    )
    assert rrf_contribution(2, 60) == pytest.approx(
        1 / 62
    )


@pytest.mark.parametrize(
    "rank,rrf_k",
    [
        (0, 60),
        (-1, 60),
        (1, 0),
        (1, -1),
    ],
)
def test_rrf_invalid_parameters(rank, rrf_k):
    """非法排名或 RRF 常数必须报错。"""

    with pytest.raises(ValueError):
        rrf_contribution(rank, rrf_k)


def test_dense_only_keeps_order(service):
    """只有 Dense 时，融合后的排名不应改变。"""

    results = fuse(
        service,
        dense_ids=["A", "B", "C"],
        bm25_ids=[],
    )

    assert ids(results) == ["A", "B", "C"]


def test_bm25_only_keeps_order(service):
    """只有 BM25 时，融合后的排名不应改变。"""

    results = fuse(
        service,
        dense_ids=[],
        bm25_ids=["C", "B", "A"],
    )

    assert ids(results) == ["C", "B", "A"]


def test_duplicate_documents_merged(service):
    """同一个文档在两路出现时，只应保留一份。"""

    results = fuse(
        service,
        dense_ids=["A", "B", "C"],
        bm25_ids=["B", "D", "A"],
    )

    assert len(results) == 4
    assert set(ids(results)) == {"A", "B", "C", "D"}

    a = next(
        item for item in results
        if item.document.metadata["chunk_id"] == "A"
    )

    assert a.dense_rank == 1
    assert a.bm25_rank == 3


def test_rrf_scores_are_added(service):
    """两路都召回的文档，应该累加两路贡献。"""

    results = fuse(
        service,
        dense_ids=["A", "B"],
        bm25_ids=["B", "A"],
    )

    scores = {
        item.document.metadata["chunk_id"]: item.rrf_score
        for item in results
    }

    expected = 1 / 61 + 1 / 62

    assert scores["A"] == pytest.approx(expected)
    assert scores["B"] == pytest.approx(expected)


def test_rrf_ranking(service):
    """两路排名共同决定最终结果。"""

    results = fuse(
        service,
        dense_ids=["A", "B", "C"],
        bm25_ids=["B", "A", "D"],
    )

    # A、B 都出现两次，得分高于 C、D。
    # A、B 分数相同，按 Dense 排名打破并列。
    assert ids(results) == ["A", "B", "C", "D"]


def test_rrf_can_change_dense_ranking(service):
    """验证 BM25 的排名贡献确实可以改变 Dense 排名。"""

    results = fuse(
        service,
        dense_ids=["A", "B", "C", "D"],
        bm25_ids=["C", "B", "E", "F"],
    )

    ranked = ids(results)

    # B、C 都获得双路分数
    assert ranked.index("B") < ranked.index("A")
    assert ranked.index("C") < ranked.index("A")

    # 候选池没有真正删除 A
    assert "A" in ranked


def test_same_chunk_id_deduplicates_different_objects(service):
    """即使是两个不同 Document 对象，同 ID 也应合并。"""

    dense_doc = make_doc("A", "Dense 文本")
    bm25_doc = make_doc("A", "BM25 文本")

    results = service._rrf_fuse(
        dense_results=[(dense_doc, 0.1)],
        bm25_results=[
            BM25Result(
                document=bm25_doc,
                score=3.5,
                rank=1,
            )
        ],
        rrf_k=60,
    )

    assert len(results) == 1
    assert results[0].rrf_score == pytest.approx(
        2 / 61
    )


def test_rrf_empty_results(service):
    """两路都没有候选文档，应返回空列表。"""

    results = fuse(
        service,
        dense_ids=[],
        bm25_ids=[],
    )

    assert results == []
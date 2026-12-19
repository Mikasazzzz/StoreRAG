"""共享的 Reciprocal Rank Fusion 计算。"""


def rrf_contribution(rank: int, rrf_k: int) -> float:
    """计算某一排名列表对一个文档的 RRF 贡献。"""

    if rank < 1:
        raise ValueError("RRF rank 必须从 1 开始")
    if rrf_k < 1:
        raise ValueError("rrf_k 必须大于 0")
    return 1 / (rrf_k + rank)

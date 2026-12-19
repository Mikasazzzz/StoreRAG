"""可选 CrossEncoder 重排。"""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from app.services.query_utils import normalize_query
from app.services.retrieval_models import HybridSearchResult


class RerankerUnavailableError(RuntimeError):
    """Reranker 已启用但本地模型不可用。"""


class RerankerService:
    """使用可选 CrossEncoder 对 RRF 融合候选进行重排。"""

    def __init__(
        self,
        enabled: bool = False,
        model_path: str | None = None,
        device: str = "cpu",
    ):
        self.enabled = enabled
        self.model_path = model_path
        self.device = device
        self.mode = "disabled"
        self.model = None

        if enabled:
            if not model_path:
                raise RerankerUnavailableError(
                    "RERANK_ENABLED=true，但未配置 "
                    "RERANKER_MODEL_PATH"
                )

            local_model_path = Path(
                model_path
            ).expanduser()
            if not local_model_path.exists():
                raise RerankerUnavailableError(
                    "CrossEncoder 本地模型不存在："
                    f"{local_model_path}. "
                    "不会自动下载远程模型。"
                )

            from sentence_transformers import CrossEncoder

            try:
                self.model = CrossEncoder(
                    str(local_model_path),
                    device=device,
                    local_files_only=True,
                )
            except Exception as exc:
                raise RerankerUnavailableError(
                    "CrossEncoder 模型加载失败："
                    f"{local_model_path}"
                ) from exc

            self.mode = "cross_encoder"

    @property
    def cache_signature(self) -> str:
        """返回影响排序结果的模型配置签名。"""

        if self.mode == "cross_encoder":
            if not self.model_path:
                return "cross_encoder:injected"
            model_hash = sha256(
                self.model_path.encode("utf-8")
            ).hexdigest()[:12]
            return f"cross_encoder:{model_hash}"

        return self.mode

    def rerank(
        self,
        query: str,
        candidates: list[HybridSearchResult], # 此处的候选集是RRF排序过后的
        top_k: int,
        enabled: bool = True,
    ) -> list[HybridSearchResult]:
        """对候选重排；禁用时截取 Top-K，启用但不可用时抛错。"""

        if top_k < 1:
            raise ValueError("top_k 必须大于 0")
        if not candidates:
            return []

        if not enabled:
            return candidates[:top_k]

        if self.model is None:
            raise RerankerUnavailableError(
                "Reranker 已启用，但 CrossEncoder 模型未加载"
            )

        normalized_query = normalize_query(query)
        raw_scores = self.model.predict([
            (normalized_query, candidate.document.page_content)
            for candidate in candidates
        ])

        # CrossEncoder.predict 已经应用模型配置的 activation_fn。
        # 这里不再执行 Sigmoid，避免概率结果被重复变换。
        reranked = [
            replace(
                candidate,
                rerank_score=self._to_score(raw_score),
            )
            for candidate, raw_score in zip(
                candidates,
                raw_scores,
            )
        ]
        reranked.sort(
            key=lambda candidate: (
                candidate.rerank_score
                if candidate.rerank_score is not None
                else float("-inf"),
                candidate.rrf_score,
            ),
            reverse=True,
        )
        return reranked[:top_k]

    @staticmethod
    def _to_score(value) -> float:
        """兼容 CrossEncoder 返回标量、单元素数组或张量。"""

        if hasattr(value, "item"):
            return float(value.item())
        return float(value)

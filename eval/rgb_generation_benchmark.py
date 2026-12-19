
"""RGB 中文生成评估：使用固定上下文调用 KnowFlow 的 LLM。"""

import argparse
import json
import time
from pathlib import Path

from app.core.config import get_settings
from app.services.rag_service import RAGService


ROOT = Path(__file__).resolve().parents[1]

DEFAULT_INPUT = (
    ROOT / "eval" / "results" / "rgb_context_0.4.jsonl"
)

DEFAULT_OUTPUT = (
    ROOT / "eval" / "results" / "rgb_generation_0.4.jsonl"
)


class FixedRGBContextService:
    """替换检索阶段，直接提供 RGB 预先构造的上下文。"""

    def __init__(self):
        self.context_text = ""

    def build_context(self, query: str, **kwargs) -> str:
        return self.context_text


def load_cases(path: Path, limit: int) -> list[dict]:
    """读取已经准备好的 RGB 测试输入。"""

    if not path.is_file():
        raise FileNotFoundError(f"输入文件不存在：{path}")

    cases = []

    with path.open("r", encoding="utf-8") as f:
        for line_number, line in enumerate(f, start=1):
            if not line.strip():
                continue

            case = json.loads(line)

            required = {
                "id", "query", "context_text",
                "reference_answer", "passages",
            }

            missing = required - case.keys()

            if missing:
                raise ValueError(
                    f"第 {line_number} 行缺少字段：{missing}"
                )

            if not isinstance(case["query"], str):
                raise ValueError("query 必须是字符串")

            if not isinstance(case["context_text"], str):
                raise ValueError("context_text 必须是字符串")

            if not case["query"].strip():
                raise ValueError("问题不能为空")

            if not case["context_text"].strip():
                raise ValueError("上下文不能为空")

            cases.append(case)

            if len(cases) >= limit:
                break

    if not cases:
        raise ValueError("没有可评估的 RGB 样本")

    return cases


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input", type=Path, default=DEFAULT_INPUT
    )
    parser.add_argument(
        "--output", type=Path, default=DEFAULT_OUTPUT
    )
    parser.add_argument(
        "--limit", type=int, default=3
    )

    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit 必须大于 0")

    cases = load_cases(args.input, args.limit)

    # 创建固定上下文服务，避免重新执行 FAISS/BM25
    context_service = FixedRGBContextService()

    # 复用 KnowFlow 的真实 Prompt + LLM
    rag_service = RAGService(
        context_service=context_service
    )

    settings = get_settings()

    args.output.parent.mkdir(
        parents=True, exist_ok=True
    )

    success_count = 0
    failed_count = 0

    print("===== RGB Generation Benchmark =====")
    print(f"待评估问题数：{len(cases)}")
    print(f"LLM 模型：{settings.LLM_MODEL}")

    # 每次运行重新写入输出文件，避免混入旧结果
    with args.output.open("w", encoding="utf-8") as f:

        for index, case in enumerate(cases, start=1):
            question = case["query"]

            # 每道题切换到属于自己的 RGB 上下文
            context_service.context_text = case[
                "context_text"
            ]

            record = {
                "id": case["id"],
                "question": question,
                "reference_answer": case["reference_answer"],
                "context_text": case["context_text"],
                "passages": case["passages"],
                "passage_num": case.get("passage_num"),
                "noise_rate": case.get("noise_rate"),
                "answerable_from_context": case.get(
                    "answerable_from_context"
                ),
                "llm_model": settings.LLM_MODEL,
                "evaluation_mode": "fixed_context",
                "generated_answer": None,
                "latency_ms": None,
                "status": "failed",
                "error_type": None,
            }

            started = time.perf_counter()

            try:
                # 走真实 RAGService 的 Prompt + LLM
                # 但固定上下文服务不会执行真实检索
                answer = rag_service.ask(
                    question,
                    strategy="dense",
                    rerank=False,
                )

                record["generated_answer"] = answer
                record["status"] = "success"
                success_count += 1

            except Exception as exc:
                record["error_type"] = type(exc).__name__
                failed_count += 1

            finally:
                record["latency_ms"] = round(
                    (time.perf_counter() - started) * 1000,
                    2,
                )

            # 每完成一题就保存，避免中途失败丢失结果
            f.write(
                json.dumps(record, ensure_ascii=False)
                + "\n"
            )
            f.flush()

            print(f"\n[{index}/{len(cases)}] {question}")
            print(f"状态：{record['status']}")
            print(f"耗时：{record['latency_ms']} ms")

            if record["status"] == "success":
                print(
                    "回答：",
                    record["generated_answer"][:200],
                )
            else:
                print(
                    "错误类型：",
                    record["error_type"],
                )

    print("\n===== Summary =====")
    print(f"成功：{success_count}")
    print(f"失败：{failed_count}")
    print(f"结果文件：{args.output}")


if __name__ == "__main__":
    main()

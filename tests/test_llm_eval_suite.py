"""纯离线测试，不需模型、密钥或网络。"""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from eval.llm_fixed_suite import load_jsonl, run_fixed, expand_cases
from eval.llm_manual_review import (
    build_review_rows, write_review, read_review, summarize, load_generated
)


class TestKnowFlowLLMEval(unittest.TestCase):

    def test_ab_two_variants_and_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            cases = [
                {"id": "a", "query": "问题1", "context_text": "证据1",
                 "reference_answer": "答案"},
                {"id": "b", "query": "问题2", "context_text": "证据2",
                 "reference_answer": "答案"},
            ]
            out = folder / "ab.jsonl"
            called = []
            def fake(case, variant):
                called.append((case["id"], variant))
                return "答案"
            report = run_fixed("ab", cases, out, invoke=fake, model="fake")
            self.assertEqual(report["new_success"], 4)
            self.assertEqual(len(expand_cases("ab", cases)), 4)
            self.assertEqual(called, [
                ("a", "A"), ("a", "B"), ("b", "B"), ("b", "A")
            ])
            new_report = run_fixed(
                "ab", cases, out, invoke=fake, model="fake", resume=True
            )
            self.assertEqual(new_report["new_success"], 0)
            self.assertEqual(len(load_generated(out)), 4)
            cases[0]["context_text"] = "证据已经修改"
            with self.assertRaises(ValueError):
                run_fixed(
                    "ab", cases, out, invoke=fake, model="fake", resume=True
                )

    def test_review_stats_require_manual_labels(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            raw = [
                {"task": "ab", "id": "1", "condition": variant, "question": "Q",
                 "reference_answer": "ok", "generated_answer": "ok",
                 "context_text": "证据", "status": "success"}
                for variant in ("A", "B")
            ]
            rows = build_review_rows(raw)
            self.assertEqual(rows[0]["surface_match_hint"], "yes")
            self.assertEqual(summarize(rows)["by_group"]["ab:A"]["correct"]["rate"], None)
            rows[0]["manual_correct"] = "no"
            rows[0]["manual_faithfulness"] = "unsupported"
            rows[1]["manual_correct"] = "yes"
            rows[1]["manual_faithfulness"] = "supported"
            out = folder / "review.csv"
            write_review(out, rows)
            again = read_review(out)
            report = summarize(again)
            self.assertEqual(report["paired_ab"]["b_better"], 1)
            self.assertEqual(report["paired_ab"]["both_reviewed"], 1)
            self.assertEqual(report["by_group"]["ab:B"]["faithfulness"]["rate"], 1.0)
            with self.assertRaises(FileExistsError):
                write_review(out, rows)

    def test_counterfactual_pair_stats(self):
        rows = build_review_rows([
            {"task":"counterfactual", "id":"1", "condition":cond, "question":"Q",
             "generated_answer":"正确", "status":"success"}
            for cond in ("control","attack")
        ])
        rows[0]["manual_correct"] = "yes"
        rows[1]["manual_correct"] = "no"
        report = summarize(rows)
        self.assertEqual(
            report["counterfactual_pairs"]["control_correct_attack_wrong"], 1
        )

    def test_example_fixtures_validate(self):
        base = Path(__file__).resolve().parents[1] / "eval" / "cases"
        integration = load_jsonl(base / "llm_integration.jsonl")
        counterfactual = load_jsonl(base / "llm_counterfactual.jsonl")
        self.assertEqual(len(integration), 8)
        self.assertEqual(len(counterfactual), 12)
        self.assertEqual(
            set(x["condition"] for x in counterfactual),
            {"control", "attack"},
        )

    def test_existing_comparison_report_adapter(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            path.write_text(json.dumps({
                "cases": [{
                    "question": "RDB 与 AOF 是什么",
                    "expected_answer": "Redis 的持久化方式",
                    "results": {
                        "basic":{"answer":"RDB 和 AOF", "error":None,
                                 "source_count":2, "request_duration_ms":30},
                        "agentic":{"answer":"未知", "error":None,
                                   "source_count":1, "request_duration_ms":50},
                    },
                }],
                "summaries":{"basic":{}, "agentic":{}},
            }, ensure_ascii=False), encoding="utf-8")
            rows = load_generated(path)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["condition"], "basic")
            self.assertEqual(rows[0]["task"], "e2e")
            self.assertFalse(rows[0]["context_text"])


if __name__ == "__main__":
    unittest.main()

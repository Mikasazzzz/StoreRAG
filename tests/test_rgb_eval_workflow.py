import csv
import json
from pathlib import Path

import pytest

from eval.rgb_finalize_review import canonical_rate, finalize
from eval.rgb_rejection_pipeline import (
    prepare_review, reference_string_found, summarize,
)


def test_rate_normalization():
    assert canonical_rate("0.0") == "0.0"
    assert canonical_rate("0") == "0.0"
    assert canonical_rate(0.4) == "0.4"
    assert canonical_rate("0.80") == "0.8"
    with pytest.raises(ValueError):
        canonical_rate("1.0")


def test_finalize_creates_csv_and_summary(tmp_path):
    for rate in ("0.0", "0.4", "0.8"):
        cases = [
            {
                "id": str(i),
                "question": f"问题{i}",
                "reference_answer": ["12人"],
                "generated_answer": (
                    "1月17日" if rate == "0.8" and i == 9 else "12人"
                ),
                "status": "evaluated",
                "surface_match": not (rate == "0.8" and i == 9),
            }
            for i in range(20)
        ]
        (tmp_path / f"rgb_score_{rate}.json").write_text(
            json.dumps({"cases": cases}, ensure_ascii=False),
            encoding="utf-8",
        )
    result = finalize(tmp_path)
    assert result["overall"]["confirmed_correct"] == 59
    assert result["overall"]["confirmed_accuracy"] == 59/60
    assert result["summary"][2]["confirmed_accuracy"] == 0.95
    with (tmp_path / "rgb_manual_review.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 60
    assert [
        (r["noise_rate"], r["id"])
        for r in rows if r["final_status"] == "incorrect"
    ] == [("0.8", "9")]

    # 重复运行时应备份旧表，并得到相同结果
    finalize(tmp_path)
    assert list(tmp_path.glob("rgb_manual_review.*.bak.csv"))


def test_rejection_candidates_do_not_fake_confirmed_rate(tmp_path):
    gen = tmp_path / "rgb_generation_1.0.jsonl"
    records = [
        {
            "id": 1, "question": "人数",
            "reference_answer": ["12人"],
            "generated_answer": "根据所给资料无法确定。",
            "context_text": "没有可用的事故信息",
            "noise_rate": 1.0, "status": "success",
        },
        {
            "id": 2, "question": "人数",
            "reference_answer": ["12人"],
            "generated_answer": "人数是12人。",
            "context_text": "无关上下文",
            "noise_rate": 1.0, "status": "success",
        },
    ]
    gen.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
        encoding="utf-8",
    )
    review_path = tmp_path / "review.csv"
    rows = prepare_review(gen, review_path)
    assert [r["auto_flag"] for r in rows] == [
        "refusal_candidate", "answer_candidate"
    ]
    report = summarize(review_path, tmp_path / "summary.json")
    assert report["auto_refusal_candidate_rate"] == 0.5
    assert report["confirmed_rejection_rate"] is None
    assert report["review_coverage"] == 0.0


def test_reference_string_found_nested():
    assert reference_string_found("回答是十二人", [["12人", "十二人"]])
    assert not reference_string_found("无关消息", [["12人", "十二人"]])

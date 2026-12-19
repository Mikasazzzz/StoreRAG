
"""RGB 答案匹配规则测试。"""

from eval.rgb_answer_evaluator import (
    match_reference_items,
    needs_manual_review,
)


def test_single_answer():
    passed, _, _ = match_reference_items(
        "事故造成12人死亡。",
        ["12人"],
    )
    assert passed is True


def test_all_required_answers():
    passed, _, _ = match_reference_items(
        "东盟、中国、日本、韩国、澳大利亚、新西兰",
        ["东盟", "中国", "日本", "韩国", "澳大利亚", "新西兰"],
    )
    assert passed is True


def test_missing_required_answer():
    passed, _, missing = match_reference_items(
        "中国、日本、韩国",
        ["中国", "日本", "韩国", "澳大利亚"],
    )
    assert passed is False
    assert missing == ["澳大利亚"]


def test_nested_alternatives():
    passed, _, _ = match_reference_items(
        "事故造成十二人死亡。",
        [["12人", "十二人"], "死亡"],
    )
    assert passed is True


def test_negation_requires_review():
    answer = "事故死亡人数并不是12人。"

    passed, _, _ = match_reference_items(
        answer, ["12人"]
    )

    # 子串匹配仍会通过，因此必须标记复核
    assert passed is True
    assert needs_manual_review(answer) is True





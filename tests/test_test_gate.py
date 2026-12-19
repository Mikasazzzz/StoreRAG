"""测试门禁解析和判定逻辑的单元测试。"""

from pathlib import Path
from xml.etree import ElementTree

from scripts.run_test_gate import (
    TestSummary as JUnitSummary,
    evaluate_gate,
    parse_junit_report,
)


def _write_report(
    path: Path,
    cases: list[tuple[str, str | None]],
) -> None:
    root = ElementTree.Element("testsuites")
    suite = ElementTree.SubElement(
        root,
        "testsuite",
        {"name": "pytest"},
    )

    for file_name, outcome in cases:
        case = ElementTree.SubElement(
            suite,
            "testcase",
            {
                "name": f"case-{file_name}",
                "classname": file_name.replace("/", ".")[:-3],
                "file": file_name,
            },
        )
        if outcome:
            ElementTree.SubElement(case, outcome)

    ElementTree.ElementTree(root).write(
        path,
        encoding="utf-8",
        xml_declaration=True,
    )


def test_gate_accepts_complete_success_report(tmp_path):
    report = tmp_path / "pytest.xml"
    _write_report(
        report,
        [
            ("tests/test_health_capabilities.py", None),
            ("tests/test_rag_graph.py", None),
        ],
    )

    summary = parse_junit_report(report)
    decision = evaluate_gate(
        summary,
        min_tests=2,
        max_skipped=0,
        required_test_files=(
            "tests/test_health_capabilities.py",
            "tests/test_rag_graph.py",
        ),
    )

    assert summary.total == 2
    assert decision.passed is True


def test_gate_rejects_test_count_regression(tmp_path):
    report = tmp_path / "pytest.xml"
    _write_report(
        report,
        [("tests/test_rag_graph.py", None)],
    )

    decision = evaluate_gate(
        parse_junit_report(report),
        min_tests=2,
        max_skipped=0,
        required_test_files=(
            "tests/test_rag_graph.py",
        ),
    )

    assert decision.passed is False
    assert any("低于门禁" in reason for reason in decision.reasons)


def test_gate_rejects_reported_failures_and_errors(tmp_path):
    report = tmp_path / "pytest.xml"
    _write_report(
        report,
        [
            ("tests/test_metrics.py", "failure"),
            ("tests/test_rag_graph.py", "error"),
        ],
    )

    summary = parse_junit_report(report)
    decision = evaluate_gate(
        summary,
        min_tests=1,
        max_skipped=0,
        required_test_files=(
            "tests/test_metrics.py",
            "tests/test_rag_graph.py",
        ),
    )

    assert summary.failures == 1
    assert summary.errors == 1
    assert decision.passed is False
    assert any("失败测试" in reason for reason in decision.reasons)
    assert any("错误测试" in reason for reason in decision.reasons)


def test_gate_rejects_missing_required_file_and_skip():
    summary = JUnitSummary(
        total=3,
        failures=0,
        errors=0,
        skipped=1,
        files=frozenset({"tests/test_metrics.py"}),
    )

    decision = evaluate_gate(
        summary,
        min_tests=1,
        max_skipped=0,
        required_test_files=(
            "tests/test_metrics.py",
            "tests/test_api_end_to_end.py",
        ),
    )

    assert decision.passed is False
    assert any("跳过测试" in reason for reason in decision.reasons)
    assert any(
        "test_api_end_to_end.py" in reason
        for reason in decision.reasons
    )

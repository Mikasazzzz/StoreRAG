"""KnowFlow 本地与 CI 共用的测试门禁。

门禁不仅检查 pytest 退出码，还检查最低测试数量、关键测试文件是否实际执行、
失败/错误数量和跳过数量，防止测试被大面积删除后仍然"绿灯"。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree


DEFAULT_REQUIRED_TEST_FILES = (
    "tests/test_api_end_to_end.py",
    "tests/test_conversation_memory.py",
    "tests/test_health_capabilities.py",
    "tests/test_hybrid_search.py",
    "tests/test_intent_router.py",
    "tests/test_metrics.py",
    "tests/test_observability.py",
    "tests/test_rag_graph.py",
    "tests/test_retrieval_configuration.py",
    "tests/test_test_gate.py",
    "tests/test_tool_gateway.py",
)


@dataclass(frozen=True)
class TestSummary:
    """JUnit 报告中与门禁判定相关的汇总数据。"""

    total: int
    failures: int
    errors: int
    skipped: int
    files: frozenset[str]


@dataclass(frozen=True)
class GateDecision:
    """门禁判定结果及失败原因。"""

    passed: bool
    reasons: tuple[str, ...]


def _test_file(testcase: ElementTree.Element) -> str | None:
    """从 pytest JUnit 用例中提取规范化测试文件路径。"""

    file_name = testcase.attrib.get("file")
    if file_name:
        return file_name.replace("\\", "/").lstrip("./")

    class_name = testcase.attrib.get("classname", "")
    parts = class_name.split(".")
    if len(parts) >= 2:
        return "/".join(parts[:2]) + ".py"
    return None


def parse_junit_report(report_path: Path) -> TestSummary:
    """解析 pytest 生成的 JUnit XML，不依赖控制台文本格式。"""

    try:
        root = ElementTree.parse(report_path).getroot()
    except (OSError, ElementTree.ParseError) as exc:
        raise ValueError(
            f"无法读取测试报告：{report_path}"
        ) from exc

    testcases = list(root.iter("testcase"))
    files = {
        file_name
        for testcase in testcases
        if (file_name := _test_file(testcase))
    }

    return TestSummary(
        total=len(testcases),
        failures=sum(
            1
            for testcase in testcases
            if testcase.find("failure") is not None
        ),
        errors=sum(
            1
            for testcase in testcases
            if testcase.find("error") is not None
        ),
        skipped=sum(
            1
            for testcase in testcases
            if testcase.find("skipped") is not None
        ),
        files=frozenset(files),
    )


def evaluate_gate(
    summary: TestSummary,
    *,
    min_tests: int,
    max_skipped: int,
    required_test_files: tuple[str, ...],
) -> GateDecision:
    """根据测试报告执行可解释的质量门禁判定。"""

    reasons = []

    if summary.total < min_tests:
        reasons.append(
            f"实际执行 {summary.total} 项测试，低于门禁要求的 "
            f"{min_tests} 项"
        )
    if summary.failures:
        reasons.append(f"存在 {summary.failures} 个失败测试")
    if summary.errors:
        reasons.append(f"存在 {summary.errors} 个错误测试")
    if summary.skipped > max_skipped:
        reasons.append(
            f"存在 {summary.skipped} 个跳过测试，超过允许值 "
            f"{max_skipped}"
        )

    missing_files = [
        required
        for required in required_test_files
        if required not in summary.files
    ]
    if missing_files:
        reasons.append(
            "关键测试文件未执行：" + ", ".join(missing_files)
        )

    return GateDecision(
        passed=not reasons,
        reasons=tuple(reasons),
    )


def _run(command: list[str]) -> int:
    """运行子进程并实时转发输出。"""

    print("执行:", " ".join(command))
    return subprocess.run(
        command,
        check=False,
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    ).returncode


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="运行 KnowFlow 完整测试门禁",
    )
    parser.add_argument(
        "--min-tests",
        type=int,
        default=130,
        help="门禁要求的最少测试用例数，默认 130",
    )
    parser.add_argument(
        "--max-skipped",
        type=int,
        default=27,
        help=(
            "允许跳过的测试数，默认 27；"
            "对应需显式 opt-in 的 live ACL 测试"
        ),
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path(".runtime/test-results/pytest.xml"),
        help="JUnit 报告输出路径",
    )
    parser.add_argument(
        "--require-test-file",
        action="append",
        default=[],
        help="额外要求必须执行的测试文件，可重复传入",
    )
    parser.add_argument(
        "--pytest-arg",
        action="append",
        default=[],
        help="追加给 pytest 的参数，可重复传入",
    )
    parser.add_argument(
        "--skip-compile",
        action="store_true",
        help="跳过 app/tests/scripts 的 compileall 检查",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()

    if args.min_tests < 1:
        print("门禁失败：--min-tests 必须大于 0", file=sys.stderr)
        return 1
    if args.max_skipped < 0:
        print("门禁失败：--max-skipped 不能小于 0", file=sys.stderr)
        return 1

    if not args.skip_compile:
        compile_code = _run([
            sys.executable,
            "-m",
            "compileall",
            "-q",
            "app",
            "tests",
            "scripts",
        ])
        if compile_code != 0:
            print(
                "门禁失败：Python 语法编译检查未通过",
                file=sys.stderr,
            )
            return compile_code

    report_path = args.report.resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.unlink(missing_ok=True)

    pytest_code = _run([
        sys.executable,
        "-m",
        "pytest",
        "-q",
        f"--junitxml={report_path}",
        *args.pytest_arg,
    ])

    try:
        summary = parse_junit_report(report_path)
    except ValueError as exc:
        print(f"门禁失败：{exc}", file=sys.stderr)
        return 1

    required_files = tuple(dict.fromkeys([
        *DEFAULT_REQUIRED_TEST_FILES,
        *args.require_test_file,
    ]))
    decision = evaluate_gate(
        summary,
        min_tests=args.min_tests,
        max_skipped=args.max_skipped,
        required_test_files=required_files,
    )

    print(
        "测试汇总:",
        {
            "total": summary.total,
            "failures": summary.failures,
            "errors": summary.errors,
            "skipped": summary.skipped,
            "files": len(summary.files),
        },
    )

    if pytest_code != 0 and not (
        summary.failures or summary.errors
    ):
        print(
            f"门禁失败：pytest 退出码为 {pytest_code}，"
            "但报告中未记录失败或错误",
            file=sys.stderr,
        )
        return 1

    if not decision.passed:
        for reason in decision.reasons:
            print(f"门禁失败：{reason}", file=sys.stderr)
        return 1

    print(
        f"测试门禁通过：{summary.total} 项测试，"
        f"{summary.skipped} 项跳过"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

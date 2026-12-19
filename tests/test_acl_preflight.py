"""验证静态检查工具自身会发现缺失装配，而不是误报全绿。"""

from pathlib import Path
import importlib.util


FILE = Path(__file__).resolve().parents[1] / "scripts" / "acl_preflight.py"
spec = importlib.util.spec_from_file_location("acl_preflight", FILE)
module = importlib.util.module_from_spec(spec)
import sys
sys.modules[spec.name] = module
spec.loader.exec_module(module)


def test_empty_project_cannot_pass_preflight(tmp_path):
    checks = module.review(tmp_path)
    assert checks
    assert any(
        not item.passed and item.level == "BLOCKER"
        for item in checks
    )


def test_missing_main_will_block_even_if_graph_modules_exist(tmp_path):
    graph = tmp_path / "app/services/rag_graph_acl.py"
    graph.parent.mkdir(parents=True)
    graph.write_text("graph_fallback_retrieve scope=scope graph_available")
    checks = module.review(tmp_path)
    assert any(
        not item.passed
        for item in checks
        if item.name == "安全 LangGraph 真正装配"
    )


def test_all_declared_signals_are_detectable(tmp_path):
    checks = module.review(tmp_path)
    for item in checks:
        file = tmp_path / item.location
        file.parent.mkdir(parents=True, exist_ok=True)
        old = file.read_text(encoding="utf-8") if file.exists() else ""
        needed = item.expected.replace(
            "需要文件存在：", ""
        ).replace("缺少：", "")
        file.write_text(old + "\n" + needed + "\n", encoding="utf-8")

    result = module.review(tmp_path)
    assert all(item.passed for item in result)


def test_missing_token_is_reported(tmp_path):
    api = tmp_path / "app/api/search.py"
    api.parent.mkdir(parents=True)
    api.write_text("get_current_principal\n")
    relevant = [
        item for item in module.review(tmp_path)
        if item.name == "Search 权限由后端生成"
    ]
    assert len(relevant) == 1
    assert not relevant[0].passed
    assert "build_retrieval_scope" in relevant[0].expected

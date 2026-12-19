#!/usr/bin/env python3
"""KnowFlow ACL 静态接线验收（只读，不连接服务、不修改数据）。

项目根目录执行：
    python scripts/acl_preflight.py --root .
    python scripts/acl_preflight.py --root . --json acl_preflight.json

返回码：0 = 静态检查无关键阻断；1 = 存在阻断。
返回码 0 并不表示 PostgreSQL / Neo4j 已通过集成测试。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Check:
    name: str
    location: str
    expected: str
    passed: bool
    level: str = "BLOCKER"


def check(root: Path, relative: str, name: str, *tokens: str, level="BLOCKER"):
    file = root / relative
    if not file.is_file():
        return Check(
            name=name, location=relative,
            expected="需要文件存在：" + ", ".join(tokens),
            passed=False, level=level,
        )
    content = file.read_text(encoding="utf-8-sig")
    missing = [token for token in tokens if token not in content]
    return Check(
        name=name, location=relative,
        expected=(
            "文件内必须包含：" + ", ".join(tokens)
            if not missing else "缺少：" + ", ".join(missing)
        ),
        passed=not missing,
        level=level,
    )


def review(root: Path) -> list[Check]:
    """检查源文件接线，而不是仅判断 ZIP 中是否有代码。"""

    c = [
        check(root, "app/main.py", "安全 LangGraph 真正装配",
              "app.services.rag_graph_acl", "build_rag_graph"),
        check(root, "app/main.py", "Neo4j 入库获取可信组织归属",
              "resolve_document_organization="),
        check(root, "app/main.py", "Tool Gateway 注入文档 ACL",
              "authorize_document_delete="),
        check(root, "app/main.py", "JWT 认证路由已注册",
              "auth_router", level="REVIEW"),
        check(root, "app/api/documents.py", "文档 API 身份验证",
              "get_current_principal"),
        check(root, "app/api/documents.py", "文档 API 读权限",
              "Action.READ_DOCUMENT", "DocumentAuthorizationService"),
        check(root, "app/api/documents.py", "文档列表按 ACL 过滤",
              "readable_documents_query"),
        check(root, "app/api/documents.py", "上传身份传递",
              "actor=actor"),
        check(root, "app/api/documents.py", "文档删除权限",
              "Action.DELETE_DOCUMENT"),
        check(root, "app/api/search.py", "Search 权限由后端生成",
              "get_current_principal", "build_retrieval_scope", "scope=scope"),
        check(root, "app/api/basic_rag.py", "Basic RAG 全链路 ACL",
              "get_current_principal", "build_retrieval_scope",
              "verify_scope_unchanged", "scope=scope"),
        check(root, "app/api/chat.py", "Agentic Chat 全链路 ACL",
              "get_current_principal", "build_retrieval_scope",
              "verify_scope_unchanged", '"retrieval_scope": scope'),
        check(root, "app/services/retrieval_acl_service.py", "检索 ACL 服务",
              "build_retrieval_scope", "readable_documents_query"),
        check(root, "app/services/hybrid_search_service.py", "Hybrid 范围强制校验",
              "require_retrieval_scope", "search_authorized"),
        check(root, "app/services/multi_query_service.py", "MultiQuery 范围强制校验",
              "require_retrieval_scope", "scope=scope"),
        check(root, "app/services/context_service.py", "进入 LLM 前校验来源",
              "require_retrieval_scope", "allowed_ids"),
        check(root, "app/services/conversation_acl_service.py", "会话隔离",
              "hmac.new", "scope.organization_id", "scope.actor_id"),
        check(root, "app/services/rag_request_acl_service.py", "回答前复核权限",
              "verify_scope_unchanged", "build_retrieval_scope"),
        check(root, "app/services/tool_gateway_service.py", "工具网关申请确认双检查",
              "organization_id", "authorize_document_delete",
              "_check_delete_acl"),
        check(root, "app/dependencies.py", "JWT 可信 ToolActor",
              "get_current_principal", "organization_id=principal.organization_id"),
        check(root, "app/models/document.py", "文档组织级哈希索引",
              "organization_id", "uq_documents_active_org_file_hash"),
        check(root, "app/models/document_access.py", "文档/ACL 复合组织外键",
              "fk_document_scope_document_org"),
        check(root, "app/services/graph_store_service.py", "Neo4j 逐跳限制",
              "find_paths_authorized", "r.document_id IN $allowed_document_ids",
              "r.organization_id = $organization_id"),
        check(root, "app/services/graph_query_planner_service.py", "图谓词词表隔离",
              "list_predicates_authorized"),
        check(root, "app/services/graph_retrieval_service.py", "图证据二次验证",
              "_authorized_candidates", "GraphEvidenceACLService",
              "get_chunks_authorized"),
        check(root, "app/services/graph_index_service.py", "图入库组织解析器",
              "resolve_document_organization"),
        check(root, "app/services/rag_graph_acl.py", "Graph 回退保留 ACL",
              "graph_fallback_retrieve", "scope=scope",
              "graph_available"),
    ]

    # 防护中的未开放路由不应被误报为“可用”。
    main_file = root / "app/main.py"
    if main_file.is_file():
        main_content = main_file.read_text(encoding="utf-8-sig")
        guard_enabled = (
            "block_unprotected_rag" in main_content
            and "dependencies=[Depends(block_unprotected_rag)]" in
            main_content.replace("\n", "")
        )
        c.append(Check(
            name="Chat/Basic 过渡 503 guard 已解除并完成验收",
            location="app/main.py",
            expected="请在完整集成测试通过后再解除 guard；"
                     "保留 guard 是安全的，但说明 Chat 尚未正式开放。",
            passed=not guard_enabled,
            level="REVIEW",
        ))
    return c


def main():
    parser = argparse.ArgumentParser(description="KnowFlow ACL 上线前静态检查")
    parser.add_argument("--root", default=".", help="KnowFlow 项目根目录")
    parser.add_argument("--json", dest="json_path", help="输出 JSON 报告路径")
    args = parser.parse_args()

    project = Path(args.root).resolve()
    items = review(project)
    failed_blockers = [x for x in items if not x.passed and x.level == "BLOCKER"]

    print("KnowFlow ACL 静态接线检查")
    print("项目：", project)
    print("注意：不连接 DB/Neo4j/Redis，也不会修改任何文件。")
    for item in items:
        status = "PASS" if item.passed else ("FAIL" if item.level == "BLOCKER" else "WARN")
        print(f"[{status}] {item.name}  [{item.location}]")
        if not item.passed:
            print("       ", item.expected)

    report = {
        "project": str(project),
        "passed": sum(x.passed for x in items),
        "total": len(items),
        "blockers": len(failed_blockers),
        "checks": [asdict(x) for x in items],
        "note": "静态检查通过不等于真实数据库与 API 安全验收通过。",
    }
    if args.json_path:
        target = Path(args.json_path)
        target.write_text(
            json.dumps(report, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        print("JSON 报告：", target)

    print(f"结果：{report['passed']}/{report['total']} 项符合；"
          f"{report['blockers']} 项关键阻断。")
    return 1 if failed_blockers else 0


if __name__ == "__main__":
    raise SystemExit(main())

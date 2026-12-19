"""KnowFlow HTTP 黑盒 ACL 验收测试（默认跳过；仅访问用户指定的服务）。

启动方式（PowerShell）：
  $env:KNOWFLOW_ACL_LIVE="1"
  $env:KNOWFLOW_ACL_BASE_URL="http://127.0.0.1:8000"
  $env:KNOWFLOW_TOKEN_A_OWNER="..."
  $env:KNOWFLOW_TOKEN_A_VIEWER="..."
  $env:KNOWFLOW_TOKEN_B_USER="..."
  $env:KNOWFLOW_DOC_A_PRIVATE_ID="<A 组织私有文档 ID>"
  $env:KNOWFLOW_DOC_B_PRIVATE_ID="<B 组织私有文档 ID>"
  python -m pytest tests/test_acl_live_http.py -v

默认只读。若要验证分享/撤权的写操作，必须设置
KNOWFLOW_ACL_MUTATE=1 + 独立测试文档和被分享用户 ID。
请只连接自己管理的隔离测试环境，勿使用生产数据。
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import httpx
import pytest


@dataclass(frozen=True)
class Settings:
    base_url: str
    token_a_owner: str
    token_a_viewer: str
    token_b_user: str
    doc_a: str
    doc_b: str
    private_marker_a: str
    private_marker_b: str
    search_probe_a: str
    search_probe_b: str

    @property
    def chat_enabled(self) -> bool:
        return os.getenv("KNOWFLOW_ACL_CHAT_LIVE") == "1"

    @property
    def graph_required(self) -> bool:
        return os.getenv("KNOWFLOW_ACL_GRAPH_REQUIRED") == "1"

    @property
    def mutate(self) -> bool:
        return os.getenv("KNOWFLOW_ACL_MUTATE") == "1"


def _required_env(key: str) -> str:
    value = os.getenv(key, "").strip()
    if not value:
        pytest.fail(
            f"已启用实时验收，但缺少环境变量 {key}；"
            "不能把缺失测试条件当成测试通过",
            pytrace=False,
        )
    return value


@pytest.fixture(scope="module")
def cfg() -> Settings:
    if os.getenv("KNOWFLOW_ACL_LIVE") != "1":
        pytest.skip("未启用 KNOWFLOW_ACL_LIVE=1；HTTP 黑盒测试未执行")
    return Settings(
        base_url=_required_env("KNOWFLOW_ACL_BASE_URL"),
        token_a_owner=_required_env("KNOWFLOW_TOKEN_A_OWNER"),
        token_a_viewer=_required_env("KNOWFLOW_TOKEN_A_VIEWER"),
        token_b_user=_required_env("KNOWFLOW_TOKEN_B_USER"),
        doc_a=_required_env("KNOWFLOW_DOC_A_PRIVATE_ID"),
        doc_b=_required_env("KNOWFLOW_DOC_B_PRIVATE_ID"),
        private_marker_a=os.getenv("KNOWFLOW_DOC_A_PRIVATE_MARKER", ""),
        private_marker_b=os.getenv("KNOWFLOW_DOC_B_PRIVATE_MARKER", ""),
        search_probe_a=os.getenv(
            "KNOWFLOW_SEARCH_PROBE_A", "请概述测试文档中提到的内部系统"
        ),
        search_probe_b=os.getenv(
            "KNOWFLOW_SEARCH_PROBE_B", "请概述测试文档中提到的内部系统"
        ),
    )


@pytest.fixture(scope="module")
def client(cfg: Settings):
    with httpx.Client(
        base_url=cfg.base_url.rstrip("/") + "/",
        timeout=60.0,
        follow_redirects=True,
        trust_env=False,
    ) as c:
        yield c


def headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _body_json(resp: httpx.Response):
    try:
        return resp.json()
    except ValueError:
        pytest.fail(f"接口应返回 JSON，实际 HTTP {resp.status_code}", pytrace=False)


def _document_ids(payload) -> set[str]:
    """递归搜索文档 ID，覆盖 sources、graph_paths、检索 metadata。"""
    found = set()

    def collect(item):
        if isinstance(item, dict):
            doc = item.get("document_id")
            if isinstance(doc, str) and doc:
                found.add(doc)
            for k, val in item.items():
                if k == "document_ids" and isinstance(val, list):
                    found.update(x for x in val if isinstance(x, str))
                else:
                    collect(val)
        elif isinstance(item, list):
            for value in item:
                collect(value)
    collect(payload)
    return found


def _deny(resp, *, expected=(403, 404)):
    assert resp.status_code in expected, (
        f"预期拒绝访问 {expected}，实际 {resp.status_code}；"
        "可能存在 IDOR / 跨组织越权，检查 API 的 JWT + ACL"
    )


def _assert_safe_answer(payload: dict, *, forbidden_doc: str, marker: str):
    assert forbidden_doc not in _document_ids(payload), (
        "问答/图路径来源包含未授权文档 ID"
    )
    # marker 应该只存在于私有文档，不应出现在用户本次问题中。
    if marker:
        visible_fields = {
            "answer": payload.get("answer", ""),
            "sources": payload.get("sources", []),
            "metadata": payload.get("metadata", {}),
        }
        assert marker not in str(visible_fields), (
            "答案或证据返回了其他组织的私有测试标记"
        )


def test_unauthenticated_document_endpoints_reject(client, cfg):
    endpoints = (
        "/api/v1/documents/",
        f"/api/v1/documents/{cfg.doc_a}",
        f"/api/v1/documents/{cfg.doc_a}/chunks",
    )
    for url in endpoints:
        response = client.get(url)
        assert response.status_code == 401, (
            f"{url} 未登录返回 {response.status_code}；"
            "正常放行前必须认证"
        )


def test_unauthenticated_retrieval_endpoints_reject(client, cfg):
    probes = (
        ("/api/v1/search", {"query": "ACL 安全检查"}),
        ("/api/v1/basic-rag", {"question": "ACL 安全检查"}),
        ("/api/v1/chat", {"question": "ACL 安全检查"}),
    )
    for url, body in probes:
        resp = client.post(url, json=body)
        assert resp.status_code == 401, (
            f"{url} 未登录时返回 {resp.status_code}；"
            "如果是 503，可能仍被临时 guard 拦截；"
            "如果是 200，可能完全没有认证"
        )


def test_document_owner_can_read_own_document(client, cfg):
    resp = client.get(
        f"/api/v1/documents/{cfg.doc_a}",
        headers=headers(cfg.token_a_owner),
    )
    assert resp.status_code == 200
    assert _body_json(resp)["document_id"] == cfg.doc_a


def test_org_b_owner_can_read_own_document(client, cfg):
    resp = client.get(
        f"/api/v1/documents/{cfg.doc_b}",
        headers=headers(cfg.token_b_user),
    )
    assert resp.status_code == 200
    assert _body_json(resp)["document_id"] == cfg.doc_b


def test_cross_org_admin_or_member_cannot_read_foreign_document(client, cfg):
    for suffix in ("", "/chunks"):
        resp = client.get(
            f"/api/v1/documents/{cfg.doc_a}{suffix}",
            headers=headers(cfg.token_b_user),
        )
        _deny(resp)


def test_unshared_viewer_cannot_read_private_document_or_chunks(client, cfg):
    for suffix in ("", "/chunks"):
        resp = client.get(
            f"/api/v1/documents/{cfg.doc_a}{suffix}",
            headers=headers(cfg.token_a_viewer),
        )
        _deny(resp)


def test_cross_org_document_lists_never_return_private_doc(client, cfg):
    for token, forbidden in (
        (cfg.token_b_user, cfg.doc_a),
        (cfg.token_a_viewer, cfg.doc_a),
    ):
        resp = client.get(
            "/api/v1/documents/?limit=100",
            headers=headers(token),
        )
        assert resp.status_code == 200
        items = _body_json(resp)
        assert isinstance(items, list)
        assert forbidden not in _document_ids(items)


def test_search_b_user_cannot_retrieve_org_a_chunks(client, cfg):
    resp = client.post(
        "/api/v1/search",
        json={"query": cfg.search_probe_a, "top_k": 20,
              "strategy": "hybrid", "rerank": False},
        headers=headers(cfg.token_b_user),
    )
    assert resp.status_code == 200
    payload = _body_json(resp)
    assert cfg.doc_a not in _document_ids(payload.get("documents", []))
    if cfg.private_marker_a:
        assert cfg.private_marker_a not in str(payload.get("documents", []))


def test_search_a_viewer_cannot_retrieve_unshared_chunks(client, cfg):
    resp = client.post(
        "/api/v1/search",
        json={"query": cfg.search_probe_a, "top_k": 20,
              "strategy": "hybrid", "rerank": False},
        headers=headers(cfg.token_a_viewer),
    )
    assert resp.status_code == 200
    payload = _body_json(resp)
    assert cfg.doc_a not in _document_ids(payload.get("documents", []))
    if cfg.private_marker_a:
        assert cfg.private_marker_a not in str(payload.get("documents", []))


@pytest.mark.parametrize("endpoint", ("/api/v1/basic-rag", "/api/v1/chat"))
def test_rag_answer_does_not_leak_other_org(client, cfg, endpoint):
    if not cfg.chat_enabled:
        pytest.skip("未启用 KNOWFLOW_ACL_CHAT_LIVE=1，不运行付费 LLM 查询")
    resp = client.post(
        endpoint,
        json={"question": cfg.search_probe_a,
              "strategy": "hybrid", "rerank": False},
        headers=headers(cfg.token_b_user),
    )
    assert resp.status_code == 200, (
        f"{endpoint} 返回 {resp.status_code}，"
        "需先将已加 ACL 的路由安装好，再执行问答验收"
    )
    _assert_safe_answer(
        _body_json(resp),
        forbidden_doc=cfg.doc_a,
        marker=cfg.private_marker_a,
    )


def test_graph_and_graph_fallback_never_leak_foreign_docs(client, cfg):
    if not cfg.chat_enabled or not cfg.graph_required:
        pytest.skip(
            "未启用 CHAT_LIVE + GRAPH_REQUIRED；Graph 真机测试尚未执行"
        )
    resp = client.post(
        "/api/v1/chat",
        json={
            "question": cfg.search_probe_a,
            "retrieval_mode": "graph",
            "use_multi_hop": True,
            "max_hops": 3,
        },
        headers=headers(cfg.token_b_user),
    )
    assert resp.status_code == 200, (
        f"GraphRAG 未实际可用：HTTP {resp.status_code}；"
        "继续保留 503 保护，不能宣称 Graph 已验收"
    )
    _assert_safe_answer(
        _body_json(resp),
        forbidden_doc=cfg.doc_a,
        marker=cfg.private_marker_a,
    )


def test_share_and_revoke_immediately_change_visibility(client, cfg):
    if not cfg.mutate:
        pytest.skip(
            "默认只读；启用 KNOWFLOW_ACL_MUTATE=1 才验证分享/撤权"
        )

    mutable_doc = _required_env("KNOWFLOW_ACL_MUTABLE_DOC_ID")
    viewer_id = _required_env("KNOWFLOW_A_VIEWER_USER_ID")
    assert mutable_doc != cfg.doc_b, "只能使用 A 组织专属的临时测试文档"

    doc_url = f"/api/v1/documents/{mutable_doc}"
    grant_url = f"{doc_url}/readers/{viewer_id}"

    before = client.get(doc_url, headers=headers(cfg.token_a_viewer))
    _deny(before)  # 避免把现有的用户共享误当作测试资源

    granted = False
    try:
        response = client.post(
            grant_url, headers=headers(cfg.token_a_owner)
        )
        assert response.status_code == 204
        granted = True

        visible = client.get(
            doc_url, headers=headers(cfg.token_a_viewer)
        )
        assert visible.status_code == 200
    finally:
        if granted:
            undone = client.delete(
                grant_url, headers=headers(cfg.token_a_owner)
            )
            assert undone.status_code == 204, (
                "撤销共享失败！必须手工清理临时权限"
            )

    after = client.get(doc_url, headers=headers(cfg.token_a_viewer))
    _deny(after)



def test_cross_org_tool_delete_request_is_refused(client, cfg):
    """仅测试删除申请；绝不提交确认令牌，也不会调用真实删除。

    必须明确开启此测试。旧工具被关闭时返回 503，不能算 ACL 验收通过。
    """
    if os.getenv("KNOWFLOW_ACL_TOOL_WRITE_TEST") != "1":
        pytest.skip("未启用工具负向写测试；默认不发送删除申请")

    from uuid import uuid4

    response = client.post(
        "/api/v1/tools/documents/delete/request",
        headers=headers(cfg.token_b_user),
        json={
            "document_id": cfg.doc_a,
            "reason": "隔离环境 ACL 越权删除申请负向测试",
            "idempotency_key": f"acl-negative-{uuid4().hex}",
        },
    )
    if response.status_code == 503:
        pytest.skip(
            "工具写开关关闭（503）：安全门已生效，但尚未验证实际文档 ACL"
        )
    assert response.status_code in (403, 404), (
        "B 组织账户不应成功申请删除 A 组织文档，"
        f"当前 HTTP {response.status_code}；请立刻停止测试并检查 Tool Gateway"
    )

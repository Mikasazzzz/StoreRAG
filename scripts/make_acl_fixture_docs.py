#!/usr/bin/env python3
"""生成用于 ACL 验收的非敏感测试文档，不上传、不连接任何服务。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from secrets import token_hex


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="acl_test_documents")
    args = parser.parse_args()
    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=True)

    marker_a = f"KFACL_A_PRIVATE_{token_hex(6).upper()}"
    marker_b = f"KFACL_B_PRIVATE_{token_hex(6).upper()}"

    docs = {
        "orgA_private.txt": (
            "KnowFlow ACL 隔离测试文档\n"
            "所属测试组织：A\n"
            "系统 Alpha 使用 Redis 处理队列。\n"
            "Redis 部署在测试集群 Alpha-01。\n"
            f"仅用于检验数据隔离的字符串：{marker_a}\n"
            "此处没有真实凭据，也没有生产服务器信息。\n"
        ),
        "orgB_private.txt": (
            "KnowFlow ACL 隔离测试文档\n"
            "所属测试组织：B\n"
            "系统 Beta 使用 PostgreSQL 存储任务。\n"
            "PostgreSQL 部署在测试集群 Beta-02。\n"
            f"仅用于检验数据隔离的字符串：{marker_b}\n"
            "此处没有真实凭据，也没有生产服务器信息。\n"
        ),
        "orgA_share_disposable.txt": (
            "KnowFlow ACL 分享/撤权测试专用文档\n"
            "这是一份仅供测试授权撤销的临时文档。\n"
            "初始状态：仅组织 A 的文档所有者有读取权限。\n"
        ),
        "same_content_A.txt": (
            "完全相同的测试文件正文。用于验证跨组织相同 SHA-256 上传。"
        ),
        "same_content_B.txt": (
            "完全相同的测试文件正文。用于验证跨组织相同 SHA-256 上传。"
        ),
    }

    for filename, content in docs.items():
        (out / filename).write_text(content, encoding="utf-8")

    manifest = {
        "note": "仅为测试标记，不包含真实密码或生产数据",
        "org_a_marker": marker_a,
        "org_b_marker": marker_b,
        "org_a_query": "系统 Alpha 使用什么中间件，部署在哪个测试集群？",
        "org_b_query": "系统 Beta 使用什么数据库，部署在哪个测试集群？",
        "upload_instructions": {
            "orgA_private.txt": "用 A 组织 Owner 账号上传，记录 Document ID",
            "orgB_private.txt": "用 B 组织 Owner 账号上传，记录 Document ID",
            "orgA_share_disposable.txt": (
                "用 A 组织 Owner 账号上传，初始不分享；"
                "仅用于明确开启的分享撤权测试"
            ),
            "same_content_A.txt": "可选：A 组织上传",
            "same_content_B.txt": "可选：B 组织上传，验证跨组织不冲突",
        },
    }
    (out / "fixture_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print("已在本地生成 5 份无敏感数据的测试文档：", out)
    print("请根据 fixture_manifest.json 配置验收环境变量；"
          "此脚本没有连接任何服务或自动上传数据。")


if __name__ == "__main__":
    main()

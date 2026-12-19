import argparse
from pathlib import Path

import httpx


def request_json(
    client: httpx.Client,
    method: str,
    path: str,
    **kwargs,
) -> dict:
    response = client.request(method, path, **kwargs)
    response.raise_for_status()
    return response.json()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="KnowFlow 真实服务冒烟验证"
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument(
        "--question",
        default="请概括文档的主要内容。",
    )
    parser.add_argument("--skip-chat", action="store_true")
    args = parser.parse_args()

    if not args.file.is_file():
        raise FileNotFoundError(f"文件不存在: {args.file}")

    with httpx.Client(
        base_url=args.base_url.rstrip("/"),
        timeout=120,
    ) as client:
        health = request_json(client, "GET", "/test")
        print("健康检查:", health)

        with args.file.open("rb") as file:
            upload = request_json(
                client,
                "POST",
                "/api/v1/documents/upload",
                files={
                    "file": (
                        args.file.name,
                        file,
                        "application/octet-stream",
                    )
                },
            )
        print("上传:", upload)

        search = request_json(
            client,
            "POST",
            "/api/v1/search",
            json={"query": args.question, "top_k": 3},
        )
        print(
            "检索:",
            {
                "total_results": search["total_results"],
                "documents": [
                    {
                        "source": item["source"],
                        "page_number": item["page_number"],
                        "distance": item["distance"],
                    }
                    for item in search["documents"]
                ],
            },
        )

        if not args.skip_chat:
            chat = request_json(
                client,
                "POST",
                "/api/v1/chat",
                json={"question": args.question},
            )
            print(
                "问答:",
                {
                    "answer": chat["answer"],
                    "sources": chat["sources"],
                    "metadata": chat["metadata"],
                },
            )


if __name__ == "__main__":
    main()

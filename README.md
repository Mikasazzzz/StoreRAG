门店知行 BranchWise

> 面向连锁门店运营的权限感知型 Agentic RAG 知识库与智能问答工作台。

该项目是后端知识检索与智能问答引擎，面向连锁咖啡品牌门店运营的前端应用。项目围绕 SOP、运营制度、售后规范等企业文档，构建从文档入库、混合检索、答案生成与证据溯源，到组织权限、受控操作和效果评估的全栈 RAG 系统。

![Backend](https://img.shields.io/badge/Backend-FastAPI-009688)
![Agent](https://img.shields.io/badge/Workflow-LangGraph-345B63)
![Frontend](https://img.shields.io/badge/Frontend-React%20%2B%20TypeScript-3178C6)
![Retrieval](https://img.shields.io/badge/Retrieval-FAISS%20%2B%20BM25-5068A9)
![Database](https://img.shields.io/badge/Storage-PostgreSQL%20%7C%20Redis%20%7C%20Neo4j-4169E1)

![智能问答工作台](frontend/docs/screenshots/workspace-chat.png)

[项目特性](#项目特性) · [系统架构](#系统架构) · [快速开始](#快速开始) · [API 接口](#api-接口) · [评测与实验](#评测与实验) · [测试与质量保障](#测试与质量保障)

## 项目背景

企业知识库问答不仅需要回答准确，还需要解决检索覆盖、上下文追问、证据可信度以及不同组织和角色之间的访问隔离问题。

本项目以连锁门店为业务场景，支持门店员工查询授权制度、运营编辑维护文档、管理员管理组织成员和审计受控操作。后端保留 Basic RAG 基线与完整 Agentic RAG 工作流，同时为前端提供独立的低延迟 SSE 问答接口，用于比较不同检索及生成策略的质量和成本。

## 项目特性

| 模块 | 功能与实现 |
| --- | --- |
| 文档生命周期 | PDF / TXT / Markdown 解析、中文分块、SHA-256 同组织去重、后台入库、增量索引、状态管理、失败补偿与恢复 |
| 混合检索 | BGE 向量召回、FAISS、BM25、RRF 排名融合、可选 Cross-Encoder Reranker |
| Agentic RAG | LangGraph 意图路由、资料相关性判断、Query Rewrite、Multi-Query 补救检索、答案证据自检、有限重试 |
| GraphRAG | 可选 Neo4j 实体关系抽取、图查询规划、2–4 跳路径检索、逐跳来源权限检查、普通检索回退 |
| 多轮对话 | 上下文指代改写、历史窗口、摘要压缩、Token 预算、会话 TTL 与权限范围绑定 |
| 权限与隔离 | JWT、PostgreSQL 组织成员关系、RBAC、文档级 ACL、服务端 `RetrievalScope` |
| 受控工具 | 删除申请、影响预览、人工确认、确认令牌、幂等键、过期检查与操作审计 |
| 工程化 | FAISS 版本化发布、数据库迁移、健康与就绪检查、部署配置校验、Trace、Prometheus |
| 前端工作台 | React 三栏工作台、SSE 流式问答、引用联动、知识库管理、共享设置、成员管理、移动端布局 |
| 实验评估 | DuRetrieval、Basic / Agentic RAG 对照、固定上下文评测、RGB 噪声与拒答评估 |

> **功能边界：** 当前前端默认使用轻量 SSE 流式链路；完整 Agentic RAG 和显式 GraphRAG 通过同步 API 使用。Dense 为后端默认检索策略，Reranker 与 Neo4j 默认关闭。完整自动图检索路由和 Agent 自主写工具调用不属于当前已接通能力。

## 系统架构

```mermaid
flowchart TD
    WEB["BranchWise<br/>React / TypeScript / Vite"]
    API["FastAPI API"]
    AUTH["JWT + RBAC + Document ACL"]
    SCOPE["RetrievalScope"]
    INGEST["Document Ingestion"]
    BASIC["Basic RAG"]
    AGENT["LangGraph Agentic RAG"]
    SSE["Lightweight SSE Chat"]
    SEARCH["Dense / BM25 / RRF / Reranker"]
    GRAPH["Graph Retrieval"]
    LLM["Ollama / OpenAI-compatible LLM"]
    PG[("PostgreSQL")]
    F[("FAISS")]
    R[("Redis / Local State")]
    N[("Neo4j — Optional")]
    TOOLS["Controlled Tool Gateway"]
    OBS["Trace / Metrics"]
    WEB --> API
    API --> AUTH
    AUTH --> PG
    AUTH --> SCOPE
    SCOPE --> BASIC
    SCOPE --> AGENT
    SCOPE --> SSE
    SCOPE --> SEARCH
    AUTH --> INGEST
    AUTH --> TOOLS
    BASIC --> SEARCH
    AGENT --> SEARCH
    AGENT --> GRAPH
    SSE --> SEARCH
    SEARCH --> F
    GRAPH --> N
    BASIC --> LLM
    AGENT --> LLM
    SSE --> LLM
    INGEST --> PG
    INGEST --> F
    INGEST -. optional .-> N
    TOOLS --> INGEST
    TOOLS --> R
    AGENT --> R
    SSE --> R
    BASIC --> R
    API -. telemetry .-> OBS
```

图示为逻辑架构，并非独立微服务部署拓扑。后端在 FastAPI lifespan 中初始化共享服务。

### 文档入库

```mermaid
flowchart LR
    A["Upload"] --> B["Validation + SHA-256"]
    B --> C["PostgreSQL Pending"]
    C --> D["Parse + Split"]
    D --> E["Embedding"]
    E --> F["Versioned FAISS Index"]
    D -. optional .-> G["Neo4j Graph Index"]
    F --> H["Indexed"]
    G --> H
```

文档采用后台处理方式，上传接口返回 HTTP 202。文件解析、向量写入、索引发布和数据库状态之间由入库服务协调；失败时进行补偿，并在应用启动时尝试恢复未完成任务。

### Agentic RAG 工作流

```mermaid
flowchart TD
    A["Question + conversation context"] --> B["Intent Router"]
    B -->|Non-knowledge intent| C["Direct response / clarification / refusal"]
    B -->|Knowledge query| D{"Explicit graph request?"}
    D -->|No| E["Dense / Hybrid retrieval"]
    D -->|Yes| F["ACL-aware GraphRAG"]
    F -->|Incomplete evidence| E
    F -->|Complete evidence| G{"Relevant evidence?"}
    E --> G
    G -->|Yes| H["Generate grounded answer"]
    G -->|No, retry available| I["Query rewrite / Multi-Query"]
    I --> E
    G -->|No, retry exhausted| J["Insufficient evidence"]
    H --> K{"Evidence reflection"}
    K -->|Pass| L["Answer + sources + metadata"]
    K -->|Fail, retry available| M["Regenerate"]
    M --> K
    K -->|Fail, retry exhausted| N["Reject unsupported answer"]
```

实际主工作流位于 `app/services/rag_graph_acl.py`。检索和生成重试各最多 1 次，确保工作流有界。所有知识检索路径使用服务端授权范围，显式 GraphRAG 要求图证据 ACL 已就绪，否则拒绝执行。

### 三种问答方式

| 能力 | Basic RAG `/basic-rag` | Agentic RAG `/chat` | SSE `/chat/stream` |
| --- | :---: | :---: | :---: |
| Dense / Hybrid 检索 | ✓ | ✓ | ✓ |
| 可选重排序 | ✓ | ✓ | ✓ |
| 多轮上下文、文档 ACL | ✓ | ✓ | ✓ |
| 意图路由 | — | ✓ | ✓ |
| 资料相关性判断 | — | ✓ | — |
| Query Rewrite / Multi-Query 补救 | — | ✓ | — |
| 显式 GraphRAG | — | ✓ | — |
| 答案证据自检与重试 | — | ✓ | — |
| Token 流式传输 | — | — | ✓ |

SSE 链路侧重首字延迟，不等同于完整 LangGraph 工作流的流式执行。普通会话的上下文改写与首次检索失败后的 Query Rewrite 是不同机制。

### 检索策略

Dense 使用 BGE-small-zh-v1.5 对文本向量化；Hybrid 结合 Dense 与 BM25 的排名，通过 Reciprocal Rank Fusion (RRF) 融合：

$$
\operatorname{RRF}(d)=\sum_{i=1}^{m}\frac{1}{k+\operatorname{rank}_i(d)}
$$

默认 `rrf_k=60`。重排序启用时，BGE-reranker-base 对候选 Query–Chunk 对进行精排。Multi-Query 用于首次召回不相关时的补救，通过查询扩展、结果合并与融合排序改善覆盖率。

## 技术栈

| 层级 | 组件 |
| --- | --- |
| API 与业务服务 | Python、FastAPI、Pydantic、Uvicorn |
| LLM 与工作流 | LangChain、LangGraph、Ollama / OpenAI 兼容接口 |
| 检索 | BGE-small-zh-v1.5、FAISS、BM25、RRF、BGE-reranker-base |
| 数据与迁移 | PostgreSQL、SQLAlchemy、Alembic |
| 会话与操作状态 | Redis；本地开发可使用部分进程内状态 |
| 知识图谱 | Neo4j（可选） |
| 身份与权限 | JWT（HS256）、RBAC、文档级 ACL |
| 前端 | React 19、TypeScript、Vite 7、Tailwind CSS 4、Lucide |
| 测试与评测 | pytest、Vitest、Testing Library、DuRetrieval、RGB、RAGAS 评测脚本 |
| 运行监控 | 自定义 Trace、Prometheus 指标 |

## 目录结构

```text
KnowFlow/
├── app/
│   ├── api/                 # HTTP 接口
│   ├── core/                # 配置及部署检查
│   ├── db/                  # SQLAlchemy 会话
│   ├── middleware/          # 请求追踪
│   ├── models/              # 文档与身份数据模型
│   ├── repositories/        # 数据访问
│   ├── schemas/             # API 数据结构
│   ├── security/            # JWT、RBAC 与授权策略
│   ├── services/            # 入库、检索、RAG、图谱、记忆、工具
│   ├── dependencies.py
│   └── main.py              # FastAPI 入口及共享服务装配
├── alembic/                 # 数据库迁移
├── eval/
│   ├── cases/               # 固定评测用例
│   ├── results/             # 已有实验结果
│   └── README.md            # 评测复现说明
├── scripts/                 # 初始化、迁移检查、测试门禁等
├── tests/                   # 单元与集成测试
├── frontend/                # BranchWise 前端
│   ├── src/
│   ├── docs/screenshots/
│   ├── package.json
│   └── README.md
└── README.md
```

仓库已包含 `requirements.txt`、`alembic.ini`、`.env.example`、`Dockerfile` 与 `compose.yaml`。实际运行仍需按环境准备 `.env`（可复制 `.env.example` 后替换密码与密钥）、本地模型目录和数据目录；这些本地配置与模型文件不纳入版本管理。

## 快速开始

### 1. 环境准备

- Python：建议 Python 3.11；实际支持范围以仓库锁定依赖及测试结果为准。
- Node.js：20.19+ 或 22.12+（Vite 7 要求）。
- PostgreSQL：创建 KnowFlow 数据库与专用账号。
- Redis：本地推荐配置；staging / production 配置校验要求提供 Redis。
- LLM：本地 Ollama（默认模型 `qwen3:1.7b`）或远程 OpenAI 兼容模型。
- Embedding：准备 BGE-small-zh-v1.5 模型到配置路径。
- 可选：BGE-reranker-base、Neo4j 服务及凭据。

所有后端命令均从仓库根目录执行。下文以 Windows PowerShell 为例。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Linux / macOS 激活方式：

```bash
source .venv/bin/activate
```

安装锁定依赖：

```bash
python -m pip install -r requirements.txt
```

CPU 专用环境如需避免下载 CUDA 版 PyTorch，可先安装 CPU 版 torch，再安装其余依赖（pip 会复用已满足的 `2.14.1+cpu`）：

```bash
python -m pip install "torch==2.14.1+cpu" --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
```

Dockerfile 与 CI 已采用上述 CPU 版安装顺序，并在 CI 中校验 `torch.__version__` 包含 `+cpu`。

### 2. 配置后端

在仓库根目录创建 `.env`。以下为基于 `app/core/config.py` 的本地示例，密码和模型路径必须按实际环境替换。

```dotenv
DEPLOYMENT_PROFILE=local
DEBUG=false

DATABASE_URL=postgresql+psycopg://knowflow:REPLACE_ME@127.0.0.1:5432/knowflow
REDIS_URL=redis://127.0.0.1:6379/0
JWT_SECRET_KEY=REPLACE_WITH_RANDOM_SECRET
JWT_ACCESS_MINUTES=30

LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11434/v1
OLLAMA_MODEL=qwen3:1.7b

EMBEDDING_MODEL_PATH=./models/bge-small-zh-v1.5
EMBEDDING_DEVICE=cpu
UPLOAD_DIR=data/uploads
FAISS_INDEX_DIR=data/faiss_knowledge
MAX_UPLOAD_SIZE_MB=10

RETRIEVAL_STRATEGY=dense
RETRIEVAL_DENSE_K=10
RETRIEVAL_BM25_K=10
RETRIEVAL_FINAL_K=3
RETRIEVAL_RRF_K=60

RERANK_ENABLED=false
NEO4J_ENABLED=false
CONVERSATION_ENABLED=true
OBSERVABILITY_ENABLED=true
TOOL_WRITE_ENABLED=true
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
```

本仓库统一使用 psycopg 3（`psycopg[binary]`），`DATABASE_URL` 中的驱动名需保持为 `postgresql+psycopg`，与依赖清单、Compose、CI 和 Alembic 一致。使用以下命令生成随机 JWT 密钥，再将结果写入 `.env`：

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

JWT 密钥至少 32 字节。不要提交 `.env`、真实账号密码、模型 API Key 或数据库凭据。

本地 Ollama 服务启动后，按需拉取默认模型：

```bash
ollama pull qwen3:1.7b
```

使用远程模型时替换以下配置：

```dotenv
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://YOUR_PROVIDER_ENDPOINT
LLM_API_KEY=REPLACE_ME
LLM_MODEL=YOUR_MODEL_NAME
```

### 3. 初始化数据库与管理员

补齐原项目 `alembic.ini` 后运行迁移：

```bash
python -m alembic upgrade head
python -m scripts.bootstrap_admin --org branchwise --name "门店知行演示组织" --email admin@example.com
```

根据终端提示设置并确认至少 12 位的管理员密码。该脚本用于首次初始化，已存在的组织或邮箱不能重复创建。

历史版本的文档如缺少组织及 ACL，需要先审查并按实际归属执行 `scripts/backfill_document_acl.py`，或在正确组织中重新上传。不要为省事把所有历史文档分配给同一组织。

### 4. 启动后端

```bash
python -m scripts.validate_deployment
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8765
```

| 地址 | 用途 |
| --- | --- |
| http://127.0.0.1:8765/docs | Swagger API 文档 |
| http://127.0.0.1:8765/health/live | 进程存活 |
| http://127.0.0.1:8765/health/ready | 真实依赖就绪检查 |
| http://127.0.0.1:8765/capabilities | 当前组件能力与降级情况 |

### 5. 启动前端

```powershell
cd frontend
npm ci
Copy-Item .env.example .env.local
npm run dev
```

Linux / macOS 使用 `cp .env.example .env.local`。前端默认 Mock 模式，可独立访问 http://127.0.0.1:5173/。

切换为真实 API 模式，在 `frontend/.env.local` 设置：

```dotenv
VITE_DATA_MODE=api
VITE_API_BASE_URL=
VITE_API_PROXY_TARGET=http://127.0.0.1:8765
VITE_DEFAULT_ORG_SLUG=branchwise
```

修改后重启 Vite，使用上一步创建的管理员登录。上传一份具有适当权限的文档，等待状态变为 `indexed`，然后发起问答并查看引用来源。

前端完整配置、交互及构建说明见 [frontend/README.md](frontend/README.md)。

## 可选能力配置

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `RETRIEVAL_STRATEGY` | `dense` | 可设置为 `hybrid` |
| `RETRIEVAL_DENSE_K` / `RETRIEVAL_BM25_K` | `10` / `10` | 服务默认候选池 |
| `RETRIEVAL_FINAL_K` / `RETRIEVAL_RRF_K` | `3` / `60` | 最终召回数与融合常数 |
| `RERANK_ENABLED` | `false` | 开启 Cross-Encoder 精排 |
| `RERANKER_MODEL_PATH` | `models/bge-reranker-base` | 重排序模型路径 |
| `RERANKER_DEVICE` | `cpu` | CPU 或可用的 GPU 设备 |
| `NEO4J_ENABLED` | `false` | 可选图谱索引和检索 |
| `NEO4J_URI` | `bolt://127.0.0.1:7687` | Neo4j 地址 |
| `NEO4J_USERNAME` / `NEO4J_PASSWORD` | `neo4j` / 空 | 图数据库凭据 |
| `NEO4J_DATABASE` | `neo4j` | 图数据库名称 |
| `GRAPH_MAX_INDEX_CHUNKS` | `200` | 图谱索引 Chunk 上限 |
| `CONVERSATION_TTL_SECONDS` | `86400` | 会话有效期 |
| `CONVERSATION_MAX_TURNS` | `6` | 历史压缩触发配置 |
| `CONVERSATION_KEEP_RECENT_TURNS` | `4` | 保留近期轮数 |
| `CONVERSATION_MAX_TOKENS` | `4000` | 会话 Token 预算 |
| `TOOL_CONFIRMATION_TTL_SECONDS` | `300` | 删除确认有效期 |
| `OBSERVABILITY_ENABLED` | `true` | 请求追踪与监控 |

接口显式传入的检索参数可能覆盖服务默认值；以请求 Schema 和运行元数据为准。完整默认配置位于 `app/core/config.py`。

启用 Neo4j 后，既有文档可能需要重新构建图索引，参见 `scripts/rebuild_graph.py`。仅在图服务初始化、索引构建和逐跳 ACL 校验满足要求时通过同步问答使用 `retrieval_mode=graph`；SSE 接口不支持此模式。

## API 接口

除登录及健康探测等公开接口外，知识库业务接口需要 `Authorization: Bearer <JWT>`。监控接口（含 `/metrics`）要求管理员角色的 JWT；Prometheus 抓取需配置带管理员令牌的抓取策略或改走网络隔离的专用通道。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | `/api/v1/auth/login` | 组织、邮箱、密码登录 |
| GET | `/api/v1/auth/me` | 当前身份 |
| GET / POST | `/api/v1/auth/users` | 管理员查询 / 创建成员 |
| POST | `/api/v1/documents/upload` | 异步上传并入库 |
| GET | `/api/v1/documents/` | 授权文档列表 |
| GET | `/api/v1/documents/{document_id}` | 文档详情 |
| GET | `/api/v1/documents/{document_id}/chunks` | 授权证据片段 |
| GET | `/api/v1/documents/{document_id}/readers` | 共享读者 |
| POST / DELETE | `/api/v1/documents/{document_id}/readers/{reader_id}` | 授权 / 撤销 |
| DELETE | `/api/v1/documents/{document_id}` | 保留的直接删除接口 |
| POST | `/api/v1/search` | Dense / BM25 / Hybrid 检索 |
| POST | `/api/v1/basic-rag` | 基础 RAG |
| POST | `/api/v1/chat` | 完整 Agentic RAG |
| POST | `/api/v1/chat/stream` | SSE 流式问答 |
| POST | `/api/v1/tools/documents/delete/request` | 申请删除 |
| POST | `/api/v1/tools/operations/{operation_id}/confirm` | 人工确认执行 |
| GET | `/api/v1/tools/operations/{operation_id}` | 操作状态 |
| GET | `/api/v1/tools/audit` | 管理员查看工具审计 |
| GET | `/api/v1/observability/summary` | 运行汇总 |
| GET | `/api/v1/observability/traces` | 最近 Trace |
| GET | `/api/v1/observability/traces/{trace_id}` | Trace 详情 |
| GET | `/metrics` | Prometheus 指标 |

完整请求参数及响应结构见运行时 Swagger 文档。

### 问答示例

先通过 `/api/v1/auth/login` 获取 JWT，再在 Swagger 中授权，或使用以下请求结构。

```http
POST /api/v1/auth/login
Content-Type: application/json

{
  "organization_slug": "branchwise",
  "email": "admin@example.com",
  "password": "YOUR_PASSWORD"
}
```

完整 Agentic RAG：

```http
POST /api/v1/chat
Authorization: Bearer YOUR_ACCESS_TOKEN
Content-Type: application/json

{
  "question": "顾客没有小票，可以申请退款吗？",
  "strategy": "hybrid",
  "top_k": 3,
  "use_multi_query": true,
  "rerank": false
}
```

响应包含 `question`、`answer`、`sources`、`metadata`；后续追问复用 `metadata.conversation_id`。实际回答依赖已上传且当前用户有权读取的文档，不应将示例问题视为系统内置事实。

显式图检索（需要开启 Neo4j 并完成 ACL 装配）：

```json
{
  "question": "退款申请需要经过哪些部门审核？",
  "retrieval_mode": "graph",
  "max_hops": 3
}
```

## 安全与权限

### 组织及文档级授权

| 操作 | Viewer（员工） | Editor（运营） | Admin（管理员） |
| --- | :---: | :---: | :---: |
| 问答与授权文档阅读 | ✓ | ✓ | ✓ |
| 上传文档 | — | ✓ | ✓ |
| 共享 / 撤销共享 | — | 自己的文档 | 本组织文档 |
| 受控删除 | — | 自己的文档 | 本组织文档 |
| 管理组织成员 | — | — | ✓ |
| 查看工具审计 | — | — | ✓ |

管理员权限也受组织边界约束。前端角色只控制界面入口，后端根据 JWT、有效组织成员关系、文档所有权和读者 ACL 进行最终授权。

`RetrievalScope` 由服务端生成并贯穿向量检索、BM25、Multi-Query、GraphRAG、上下文构建和会话绑定；客户端不能自行指定授权文档集合。同步响应返回前还会重新检查授权范围。

会话存储标识与用户、组织及授权文档范围绑定，避免权限变化后继续读取旧范围的后端上下文。

### 受控写操作

```mermaid
sequenceDiagram
    participant U as User
    participant W as Workspace
    participant G as Tool Gateway
    participant S as Document Service
    U->>W: Request deletion
    W->>G: Request + idempotency key
    G->>G: Authorize and inspect
    G-->>W: Preview + confirmation token
    U->>W: Explicit confirmation
    W->>G: Confirm operation
    G->>G: Reauthorize and validate token
    G->>S: Delete document
    S-->>G: Result
    G-->>W: Status and audit
```

工具网关当前实现文档删除，而非允许聊天 Agent 自主选择破坏性工具。后端另有直接删除路由；若部署要求所有删除都经过人工确认，需要统一写操作入口。

## 评测与实验

评测以现有 `eval/results/` 原始结果为依据，不将小样本实验外推为通用模型能力。详细复现步骤见 [eval/README.md](eval/README.md)。

### 1. DuRetrieval 检索评测

数据：C-MTEB/DuRetrieval dev 子集，200 个 Query、10,000 条语料、986 条正例关联，随机种子 42。CPU 重排序候选数为 20，最终返回 Top-10。

| Strategy | Recall@3 | Recall@10 | MRR@10 | NDCG@10 | Mean latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dense | 60.53% | 92.14% | 93.91% | 90.99% | 14.92 |
| Dense + Reranker | 63.83% | 93.45% | 96.63% | 94.13% | 8,169.43 |
| Hybrid | 58.29% | 89.37% | 93.87% | 88.10% | 68.83 |
| Hybrid + Reranker | 64.00% | 93.34% | 96.33% | 94.03% | 11,842.99 |

结果来源：[rerank_cpu_200.json](eval/results/rerank_cpu_200.json)、[hybrid_rerank_cpu_200.json](eval/results/hybrid_rerank_cpu_200.json)。

Dense 和 Hybrid 两组基线来自不同候选池配置的实验文件，宜优先比较各组内部重排序前后的变化。重排序提高了多项排名指标，但 CPU 推理带来显著延迟；普通 Hybrid 并未在该子集上稳定优于 Dense。

复现检索实验：

```bash
python -m eval.prepare_duretrieval
python -m eval.validate_duretrieval
python -m eval.build_duretrieval_index
python -m eval.duretrieval_benchmark
python -m eval.duretrieval_benchmark --include-rerank --rerank-candidate-k 20 --output eval/results/rerank_cpu_200.json
python -m eval.duretrieval_benchmark --include-rerank --include-hybrid-rerank --rerank-candidate-k 20 --output eval/results/hybrid_rerank_cpu_200.json
```

### 2. Basic RAG 与 Agentic RAG 对照

已有 10 道 Redis 知识问答题的历史端到端实验（7 道可回答，3 道不可回答）：

| Metric | Basic | Agentic |
| --- | ---: | ---: |
| 成功请求数 | 10/10 | 10/10 |
| 可回答题平均关键词覆盖 | 100% | 100% |
| 不可回答题表观拒答 | 3/3 | 3/3 |
| 服务端 P50 延迟 | 26.29 s | 67.58 s |
| 服务端 P95 延迟 | 40.05 s | 87.53 s |
| 平均检索重试次数 | 0 | 0.3 |

结果来源：[e2e_10_analysis.json](eval/results/e2e_10_analysis.json)。

两种方式在该小样本上的关键词覆盖及表观拒答相同，Agentic 链路延迟更高。关键词覆盖不等于事实准确率，内部 evidence reflection 也不等于独立 Faithfulness 评估，现有结果不能证明 Agentic RAG 普遍优于 Basic RAG。

历史在线评测脚本 `eval/comparison_runner.py` 尚需与当前 JWT、文档 ACL 接口对齐后再运行；已有分析结果可离线读取：

```bash
python -m eval.e2e_auto_analyze --input eval/results/e2e_10.json --output eval/results/e2e_10_analysis.json
```

### 3. RGB 噪声与拒答实验

固定上下文评测：20 道中文问题，分别在 0%、40%、80% 噪声条件下生成答案，共 60 条；另有 20 条全负例上下文拒答实验。

| 噪声比例 | 已有正确数 | 指标与口径 |
| --- | ---: | --- |
| 0% | 20/20 | 人工复核正确率 100% |
| 40% | 20/20 | 人工复核正确率 100% |
| 80% | 19/20 | 人工复核正确率 95% |
| 100% | 13/20 | 助手语义初审拒答率 65%，待独立人工复核 |

结果来源：[rgb_review_summary.json](eval/results/rgb_review_summary.json)、[rgb_rejection_summary.json](eval/results/rgb_rejection_summary.json)。

这些结果来自固定上下文生成测试，不是完整检索链路表现，也不是 RGB 官方完整数据集成绩。

此外，仓库包含固定上下文、反事实、LLM-as-Judge 和 RAGAS A/B 评测脚本；未提供经确认的完整 RAGAS 最终结果，故不报告对应分数。

## 测试与质量保障

```bash
python -m pytest -q
python scripts/run_test_gate.py
```

门禁脚本执行 Python 编译检查、pytest、JUnit XML 解析以及关键测试文件覆盖检查，默认要求至少 130 个测试、零失败、零错误，最多跳过 27 个需显式 opt-in 的 live ACL 测试（`KNOWFLOW_ACL_LIVE`、`KNOWFLOW_ACL_DB_LIVE`、`KNOWFLOW_ACL_NEO4J_LIVE`）。真实集成测试需要独立测试数据库、模型及相应服务配置，不能仅依靠 Mock 结果代替。

主要测试范围：

- JWT、组织成员资格、文档所有权、共享授权及跨组织隔离。
- FAISS 入库与索引、Hybrid、Multi-Query、GraphRAG 逐跳 ACL。
- LangGraph 状态路由、有限重试、会话隔离。
- 工具网关幂等、确认与过期、权限拒绝。
- API 端到端、健康检查、部署配置、可观测性及评测指标。

前端：

```bash
cd frontend
npm run typecheck
npm test
npm run build
```

最近一次本地验证：后端 276 passed / 27 skipped（live 测试未启用），前端 25 passed 且类型检查通过。历史评测结果不被当作最新版全量测试通过记录。

## 部署与运行维护

- `DEPLOYMENT_PROFILE` 支持 `local`、`test`、`staging`、`production`。使用 `python -m scripts.validate_deployment` 检查当前档位。
- 本地开发使用 Vite 代理；分域部署需要正确配置 `VITE_API_BASE_URL` 与后端 `CORS_ORIGINS`。
- 前端使用 `npm run build` 生成 `dist/`。生产静态服务需提供 SPA 路由回退；SSE 路径须关闭响应缓冲，设置合理超时。
- 使用持久化 PostgreSQL、Redis、上传文件及 FAISS 索引目录；启用图谱时同时备份 Neo4j。
- `staging` / `production` 的写工具配置存在可信代理校验要求，应结合当前 JWT 路径完成安全配置审查，不应只为通过校验而打开可信代理选项。
- `/metrics`、Trace 和管理接口已要求管理员 JWT，并**按组织隔离**：管理员只能查看本组织的 Trace 与聚合指标，跨组织查询返回 404；匿名请求（未验签身份）的 Trace 归属为空，不会出现在任何组织的监控结果中。仍建议配合网络隔离与访问控制，默认本地配置不可直接视为生产安全配置。

仓库包含 `Dockerfile`、`compose.yaml` 和 `.github/workflows/test-gate.yml`（Python 3.10 / 3.11 矩阵、PostgreSQL 服务、测试门禁，以及独立的前端 typecheck / 单测 / 生产构建 job），可用于本地容器化与持续测试；可用 `docker compose config` 校验编排语法、`python -m scripts.validate_deployment` 校验部署档位。线上部署与更大规模端到端评估尚未验证。

## 已知限制与 Roadmap

| 状态 | 事项 |
| --- | --- |
| 待完善 | 将自动 Hybrid / Graph 路由接入当前 ACL 版 LangGraph；目前 `auto` 走普通检索 |
| 待完善 | 完整 Agentic RAG 的流式工作流，兼顾证据检查与首字延迟 |
| 待完善 | 流式期间权限撤销与 Token 输出的安全边界；末尾权限复核无法撤回已发送 Token |
| 已实现 | Trace 与 Prometheus 指标按组织隔离，监控接口要求管理员 JWT；前端管理员入口限制不能代替 API 授权 |
| 待完善 | 统一直接删除与受控删除入口，扩展审计至登录、成员管理、ACL 变更 |
| 待完善 | ACL 感知的检索缓存；当前授权检索链路避免复用原全局缓存 |
| 待优化 | FAISS 授权候选获取、BM25 授权索引构建及 CPU Reranker 延迟 |
| 待完善 | 服务端会话列表、文档下载与版本管理、刷新令牌 |
| 待验证 | 最新版本完整测试、依赖锁定、生产部署与更大规模端到端评估 |

## 文档导航

- [BranchWise 前端文档](frontend/README.md)
- [评测复现文档](eval/README.md)
- API 文档：服务启动后的 `/docs`
- 核心实现：`app/services/rag_graph_acl.py`、`app/services/hybrid_search_service.py`、`app/services/retrieval_acl_service.py`

## License

当前提供的源码归档未包含明确的 `LICENSE` 文件。正式发布前请由项目所有者确定许可证与第三方模型、数据集、依赖的使用条款；不默认声明 MIT 或其他开源授权。

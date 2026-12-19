# 门店知行 BranchWise

面向连锁咖啡品牌门店运营场景的智能问答工作台。前端基于 React + TypeScript + Vite，
对接现有 FastAPI / LangGraph RAG 后端，支持 JWT 登录、RBAC 角色权限、文档级 ACL、
检索权限隔离、受控删除与操作审计。

![智能问答工作台](docs/screenshots/workspace-chat.png)

## 交付范围

第一版聚焦一个高质量的「智能问答工作台」，没有扩展成复杂的多页面后台：

- JWT 登录页；真实模式下未登录不进入工作台。
- 约 248px 左侧导航 + 中间对话工作台 + 320px 右侧证据面板。
- 欢迎页、推荐提问、连续追问、Markdown 回答、SSE 流式输出、引用来源、加载 / 错误 / 空状态。
- 证据面板展示文档、版本（若后端提供）、Chunk 片段、来源路径、页码与详情。
- 运营知识库抽屉：搜索、状态筛选、详情、Chunk 预览、上传、共享设置、申请删除。
- 文档级 ACL：查看已授权读者、按用户 ID 授权 / 撤销共享。
- 受控删除弹窗：申请 → 后端预览 → 用户主动确认 → 成功 / 失败 / 过期结果。
- 聊天记录保存到后端，按账号隔离；重新登录或换浏览器后可恢复。
- Mock 演示模式与真实 API 模式严格分离。
- 门店员工 / 运营编辑 / 管理员三种角色的界面入口；管理员可创建组织成员。
- 桌面端完整三栏布局；移动端单列，导航和证据面板使用抽屉。

## 技术栈

| 模块 | 选型 |
| --- | --- |
| 框架 | React 19 + TypeScript |
| 构建 | Vite 7 |
| 样式 | Tailwind CSS 4 |
| 图标 | lucide-react |
| Markdown | react-markdown + remark-gfm |
| 测试 | Vitest + Testing Library + jsdom |

## 快速开始

要求 Node.js **20.19+** 或 **22.12+**（Vite 7 要求）。

```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
npm run dev
```

打开 `http://127.0.0.1:5173/`。

默认是 **Mock 演示模式**，不需要后端、数据库、Redis 或模型。页面顶部和左下角都会
显示「演示模式」，所有数据只存在于浏览器内存。

### 切换到真实 API 模式

真实模式需要 PostgreSQL、Redis、Ollama（或远程 OpenAI 兼容模型），以及后端 `.env` 中的
`JWT_SECRET_KEY`（至少 32 字节）。

先在仓库根目录执行迁移并创建首个组织管理员：

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe scripts\bootstrap_admin.py `
  --org branchwise --name "门店知行演示组织" --email admin@branchwise.com
```

启动后端：

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8765
```

然后编辑 `frontend/.env.local`：

```env
VITE_DATA_MODE=api
VITE_API_BASE_URL=
VITE_API_PROXY_TARGET=http://127.0.0.1:8765
VITE_DEFAULT_ORG_SLUG=branchwise
```

重启 `npm run dev`，页面会先显示登录页。使用组织标识、邮箱和密码登录；登录成功后
JWT 只保存在当前标签页的 `sessionStorage`，不写入 `localStorage`。

开发服务器会把 `/api` 与 `/health` 代理到后端，因此本地开发不依赖后端 CORS 配置。

> 如果后端是旧版本，可能没有 `/api/v1/auth/*`、`/api/v1/tools/*` 或可观测性路由。
> 请使用仓库当前源码重启后端。

## 环境变量

所有变量必须以 `VITE_` 开头。它们会在构建时写入前端产物，**不能存放密钥**。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `VITE_DATA_MODE` | `mock` | `mock` 演示模式；`api` 真实后端 |
| `VITE_API_BASE_URL` | 空 | 后端地址；空表示同源，本地由 Vite 代理 |
| `VITE_API_PROXY_TARGET` | `http://127.0.0.1:8765` | 仅开发服务器使用 |
| `VITE_API_TIMEOUT_MS` | `20000` | 普通 API 超时 |
| `VITE_CHAT_TIMEOUT_MS` | `300000` | 聊天生成超时（本地模型可能较慢） |
| `VITE_DEFAULT_ORG_SLUG` | 空 | 登录页默认组织标识，可留空 |
| `VITE_DEMO_ROLE` | `editor` | Mock 模式初始演示角色：`viewer` / `editor` / `admin` |
| `VITE_MAX_UPLOAD_MB` | `10` | 上传大小限制，需与后端 `MAX_UPLOAD_SIZE_MB` 一致 |

真实模式下角色、组织成员关系和文档 ACL 全部来自后端 JWT + PostgreSQL；前端环境变量
不能指定角色，也不能作为权限依据。JWT 保存在当前标签页的 `sessionStorage`，页面刷新
仍有效，关闭标签页或 30 分钟过期后需要重新登录。

## Mock 模式与真实 API 模式

| | Mock | 真实 API |
| --- | --- | --- |
| 身份 | 内置演示用户 | JWT 登录 + PostgreSQL 组织成员 |
| 数据来源 | 浏览器内存 | FastAPI |
| 网络请求 | 无 | `/api/v1/*` |
| 文档 | 内置 SOP 示例 | PostgreSQL + FAISS + 文档 ACL |
| 问答 | 关键词匹配的演示回答 | LangGraph / LLM，按权限隔离检索 |
| 删除 | 只在 Mock 内存中生效 | 真实受控删除接口 |
| 角色切换 | 可切换，仅影响演示界面与 Mock 权限 | 不允许切换，角色来自后端 |
| 标识 | 「演示模式」 | 「API 模式」 |

两个实现位于：

- `src/services/api/ApiBackend.ts`
- `src/services/mock/MockBackend.ts`
- 统一契约：`src/types/workspace.ts` 中的 `WorkspaceBackend`

真实 API 模式不会在失败时自动退回 Mock，避免把演示结果误认为真实操作。

## 页面与交互

### 登录

- 真实模式首次打开显示登录页，需要组织标识、邮箱和密码。
- 登录后调用 `/api/v1/auth/me` 获取后端确认的 `user_id`、`organization_id` 和角色。
- JWT 保存在 `sessionStorage`，不写入 `localStorage`；30 分钟过期或后端返回 401 时自动回到登录页。
- 登录页不提供角色选择，避免把前端输入误当成权限依据。

![登录页](docs/screenshots/login.png)

### 智能问答

- 首次进入显示欢迎语、3 个推荐问题和可检索范围提示。
- 发送问题后，用户消息立即入列，助手位置显示「检索运营知识库」加载状态。
- 默认通过 `POST /api/v1/chat/stream` 接收 SSE token，边生成边渲染；完成后追加引用和运行元数据。
- 生成过程中显示光标与「正在核对引用…」，支持停止等待；完整回答仍保留 Agentic RAG 的 `/chat` 接口。
- 回答以 Markdown 渲染，支持表格、列表、代码、引用与强调。
- 回答下方展示引用 Chunk；点击正文中的 `资料 N` 或底部引用按钮，右侧证据面板切换到
  对应片段。
- 同一会话的后续提问复用后端返回的 `metadata.conversation_id`。
- 支持停止等待、错误重试、新对话、历史会话切换。
- 会话记录保存在浏览器 `localStorage`；后端只按 `conversation_id` 续接上下文。

### 证据面板

- 显示当前回答引用的文档名、版本（若有）、来源路径、页码、Chunk ID 与检索分数。
- 真实聊天响应只返回来源元数据，不返回片段正文；面板会按 `document_id` 调用
  `GET /api/v1/documents/{document_id}/chunks` 补齐内容。
- 点击「查看详情」可查看完整片段、文档 ID、Chunk ID、更新时间与分数。
- 当前后端没有「下载 / 原文预览」接口，因此详情只展示 Chunk 文本，不伪造文档下载。

### 运营知识库

- 右侧宽抽屉，桌面端为列表 + 详情两栏，移动端为列表 / 详情切换。
- 支持按文件名、路径、ID 前端搜索，以及全部 / 已入库 / 处理中 / 异常筛选。
- 处理中的文档每 6 秒自动刷新状态。
- 文档详情展示状态、文件大小、Chunk 数、更新时间、版本（若有）和片段。
- 运营编辑 / 管理员可上传文档、申请删除；门店员工只读。
- 文档列表由后端按组织、所有者、共享授权过滤，前端不会收到无权访问的文档。
- 文档创建者或管理员可以打开「共享设置」，查看读者列表并按用户 ID 授权 / 撤销读取权限。

![文档共享](docs/screenshots/document-acl.png)

### 历史会话

- 聊天记录由后端保存到 `chat_sessions`，按 `user_id + conversation_id` 隔离。
- 登录后自动分页拉取当前账号的历史会话（最多 500 个），并与本地缓存合并。
- 重新登录、刷新页面或换浏览器后，只要使用同一账号即可恢复会话与引用。
- 删除会话会同时删除后端记录；Mock 模式仍只保存在浏览器内存。

| 历史会话恢复 |
| --- |
| ![历史会话](docs/screenshots/history-server.png) |

### 管理功能

- 门店员工：无管理入口，只能问答和查看被共享的文档。
- 运营编辑：知识库维护、上传、共享/删除自己的文档。
- 管理员：额外查看删除审计、系统运行指标，并可创建组织成员。
- Mock 模式下管理页为演示数据，并明确显示「演示数据 / Mock」提示。
- 真实模式的权限最终由后端 JWT + RBAC + 文档 ACL 判断，前端隐藏按钮只是体验优化。

![用户管理](docs/screenshots/user-management.png)

## API 对接

所有请求集中在 `src/services/`，统一附加 JWT、处理超时、响应状态与错误：

| 方法 | 路径 | 前端用途 |
| --- | --- | --- |
| `POST` | `/api/v1/auth/login` | 组织标识 + 邮箱 + 密码登录 |
| `GET` | `/api/v1/auth/me` | 校验 JWT 并获取当前角色 |
| `GET` | `/api/v1/auth/users` | 管理员查看组织成员 |
| `POST` | `/api/v1/auth/users` | 管理员创建组织成员 |
| `GET` | `/api/v1/documents/` | 当前用户可读的文档列表 |
| `GET` | `/api/v1/documents/{document_id}` | 文档详情（ACL 校验） |
| `GET` | `/api/v1/documents/{document_id}/chunks` | 证据片段、文档 Chunk（ACL 校验） |
| `POST` | `/api/v1/documents/upload` | 上传文档（Admin/Editor） |
| `GET` | `/api/v1/documents/{document_id}/readers` | 查看共享读者 |
| `POST` | `/api/v1/documents/{document_id}/readers/{reader_id}` | 授权读者 |
| `DELETE` | `/api/v1/documents/{document_id}/readers/{reader_id}` | 撤销读者 |
| `POST` | `/api/v1/chat` | 完整 Agentic RAG 问答（同步） |
| `POST` | `/api/v1/chat/stream` | SSE 流式问答，JWT + 文档 ACL 与同步接口一致 |
| `GET` | `/api/v1/conversations` | 当前用户的历史会话与消息 |
| `GET` | `/api/v1/conversations/{id}` | 单个历史会话 |
| `DELETE` | `/api/v1/conversations/{id}` | 删除当前用户的历史会话 |
| `POST` | `/api/v1/tools/documents/delete/request` | 申请删除，只返回预览与令牌 |
| `POST` | `/api/v1/tools/operations/{operation_id}/confirm` | 用户确认后执行删除 |
| `GET` | `/api/v1/tools/operations/{operation_id}` | 查询操作状态（预留） |
| `GET` | `/api/v1/tools/audit?limit=100` | 管理员查看审计 |
| `GET` | `/api/v1/observability/summary` | 系统运行指标 |

聊天请求示例：

```json
{
  "question": "顾客没有小票，可以申请退款吗？",
  "top_k": 3,
  "conversation_id": "8c5b1a6f9f9d4e85a245c7880f7a48b2"
}
```

除登录和健康检查外，请求统一携带：

```http
Authorization: Bearer <JWT>
```

前端不再发送 `X-KnowFlow-User` / `X-KnowFlow-Role` 等自报身份头。发生 401 时统一清除
当前标签页 JWT 并回到登录页。

如果前后端分开部署到不同域名，后端已支持 `CORS_ORIGINS`（逗号分隔，默认包含本地 Vite
地址）；也可以通过 `VITE_API_BASE_URL` 指向独立后端。`/chat/stream` 需要允许
`Authorization` 和 `Content-Type` 请求头，SSE 响应不能被反向代理缓冲。

## 受控删除设计

```text
点击「申请删除」
  -> 生成新的幂等键
  -> POST /tools/documents/delete/request
  -> 展示后端返回的文件名 / 状态 / Chunk 数 / 预计影响 / 过期倒计时
  -> 用户主动点击「确认删除（不可撤销）」
  -> POST /tools/operations/{id}/confirm
  -> executed / failed / expired / 403 / 409 / 410 等结果
```

前端约束：

- 每次**新的删除意图**生成新的幂等键；同一意图内的请求重试复用原键。
- 确认令牌只保存在组件 `useRef` 中，关闭弹窗立即清除，不写 `localStorage`、不打印日志。
- 绝不自动调用确认接口；只有用户点击确认按钮才会提交。
- 确认窗口倒计时归零后，确认按钮被替换为「重新发起申请」，不会自动提交。
- 后端返回 410 时显示「确认窗口已过期」；不把操作伪装成成功。
- 网络超时或 5xx 时，若确认请求可能已到达后端，提供「重试确认」；后端确认接口是幂等的，
  重复确认会返回原结果。
- 申请阶段如果幂等重放导致后端不再返回令牌，弹窗会明确提示并阻止确认，要求重新发起
  新的删除意图。
- Mock 模式下的删除结果明确标注为 Mock，不会冒充真实后端操作。

## 角色与权限

| 角色 | 智能问答 | 知识库 | 上传 | 共享 / 删除 | 审计 / 运行指标 / 用户管理 |
| --- | --- | --- | --- | --- | --- |
| 门店员工 `viewer` | 可用 | 仅自己创建或被共享的文档 | 否 | 否 | 否 |
| 运营编辑 `editor` | 可用 | 自己创建或被共享的文档 | 是 | 自己创建的文档 | 否 |
| 管理员 `admin` | 可用 | 本组织全部文档 | 是 | 本组织全部文档 | 是 |

真实模式下角色来自 JWT + PostgreSQL 的 `memberships` 表，前端不提供切换；Mock 模式可切换，
但只用于展示演示界面和 Mock 权限，不构成真实后端授权。真实写操作最终由后端
`is_allowed`、文档 ACL 和工具网关共同校验。

## 目录结构

```text
frontend/
├── docs/screenshots/        # README 截图
├── public/                  # favicon
├── src/
│   ├── components/
│   │   ├── admin/           # 审计、运行指标、用户管理
│   │   ├── auth/            # 登录页
│   │   ├── brand/           # 品牌标识
│   │   ├── chat/            # 对话、Markdown、输入框、欢迎页
│   │   ├── common/          # Button / Modal / Drawer / Badge / EmptyState
│   │   ├── evidence/        # 证据面板与详情
│   │   ├── history/         # 本地历史会话
│   │   ├── knowledge/       # 知识库、上传、共享、受控删除
│   │   └── layout/          # 左侧导航
│   ├── config/              # 环境变量、角色、推荐问题
│   ├── context/             # Backend / Auth Provider
│   ├── hooks/               # 会话、证据、弹层行为
│   ├── lib/                 # HTTP、JWT 存储、格式化、引用解析、幂等键
│   ├── pages/               # WorkspacePage
│   ├── services/
│   │   ├── api/             # 真实 FastAPI 实现与 authService
│   │   └── mock/            # 内存 Mock 后端与示例 SOP
│   ├── test/                # Vitest setup
│   ├── types/               # API 与工作台类型
│   └── index.css            # Tailwind 主题与 Markdown 样式
├── .env.example
├── vite.config.ts
└── package.json
```

## 构建与测试

```powershell
cd frontend
npm run typecheck
npm test
npm run build
```

当前结果：

```text
25 tests passed
TypeScript typecheck passed
Production build passed
```

测试覆盖：

- 引用标记解析、HTTP 超时 / 错误 / 请求 ID。
- JWT Authorization 注入、登录请求不携带旧 Token、401 自动清除会话。
- SSE 流式 token 解析、静态答案事件、sources 元数据落地。
- Mock 问答的 `conversation_id` 复用。
- 前端会话 Hook 会把后端 `conversation_id` 持久化并在追问时复用。
- Mock 角色隔离：查看者只能看到被共享文档。
- 删除申请、幂等重试、令牌校验、确认、重复确认、410 过期、角色拒绝、审计权限。
- 受控删除弹窗在预览前 / 确认前绝不删除，令牌不进入 `localStorage`。
- 欢迎页、推荐问题、真实回答、证据展示、知识库抽屉。

另外已用 Playwright 在桌面 1440×900 和移动端 390×844 上走通：登录 / 退出、JWT 会话、
问答、引用联动、证据详情、知识库、上传弹窗、文档共享授权、受控删除、管理员创建成员、
审计与系统运行。真实 ACL 流程验证了：管理员共享文档 → 查看者登录后可见。

## 已知后端缺口

以下是当前仓库后端**没有**提供、前端没有自行编造的能力：

1. **历史文档需要一次性归属**：升级后旧文档可能没有组织/ACL；可运行
   `scripts/backfill_document_acl.py --organization-slug ... --owner-email ...`，
   或重新上传。该脚本只补缺失项，不覆盖已有 ACL。
2. **文档没有版本字段**：`DocumentResponse` 不含 `version`；前端显示「版本未提供」。
3. **聊天来源不含正文和文件名**：`sources` 只有 `document_id` / `chunk_id` / `source` /
   `page_number` / 分数；证据片段需要额外请求 Chunks 接口。
4. **没有文档全文搜索 / 下载预览接口**：搜索是前端过滤，详情只展示 Chunk。
5. **上传没有进度或事件流**：接口返回 202 后在后台处理，前端只能轮询文档列表。
6. **聊天请求没有幂等键**：网络重试可能重复追加一轮会话。
7. **没有刷新令牌 / 密码重置 / 成员停用界面**：JWT 30 分钟过期后需重新登录。
8. **审计只包含受控删除工具事件**：登录、创建用户、授权 ACL 等操作尚未进入统一审计。
9. **没有运营编辑可用的删除操作列表接口**：审计接口仅管理员可用。
10. **当前 8000 端口可能仍在运行旧版本**：需用仓库当前源码重启后端。

### 流式接口说明

- `/api/v1/chat/stream` 使用 JWT、文档 ACL 和 `RetrievalScope`，但只执行一次检索和一次
  流式生成，不经过 `grade_documents` / `reflect_answer`，因此更快、更稳定地输出 token。
- 完整 Agentic 流程仍保留在 `/api/v1/chat`；需要证据自检与重试时使用同步接口。
- 当前流式接口不支持 GraphRAG（`retrieval_mode=graph` / `use_multi_hop=true`），请求会
  返回 503。

## 已知限制

- Mock 数据保存在浏览器内存，刷新后恢复初始状态。
- 历史会话保存在后端 `chat_sessions`，登录后自动恢复；当前最多展示 500 个会话，
  本地缓存只作为快速打开的回退。
- 前端隐藏按钮不能替代后端授权；所有真实权限以 JWT + PostgreSQL + ACL 为准。
- 环境变量在构建时注入，修改后需要重启 `npm run dev` 或重新构建。
- 文档版本、页码、分数依赖后端返回；缺失时界面显示「未提供」而不是猜测。
- 真实模式不会自动降级成 Mock；后端不可用时显示错误，并提示切换到演示模式。

## 演示截图

| 登录页 | 文档共享 ACL |
| --- | --- |
| ![登录页](docs/screenshots/login.png) | ![文档共享](docs/screenshots/document-acl.png) |

| 流式生成中 | 流式完成与证据 |
| --- | --- |
| ![流式生成中](docs/screenshots/streaming-in-progress.png) | ![流式完成](docs/screenshots/streaming-complete.png) |

| 欢迎页 | 受控删除预览 |
| --- | --- |
| ![欢迎页](docs/screenshots/workspace-welcome.png) | ![受控删除](docs/screenshots/controlled-delete.png) |

| 移动端证据抽屉 |
| --- |
| ![移动端证据](docs/screenshots/mobile-evidence.png) |

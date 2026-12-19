/** 与 FastAPI / Pydantic 响应一一对应的领域类型。 */

export type DataMode = 'api' | 'mock'
export type Role = 'viewer' | 'editor' | 'admin'

export interface AppUser {
  id: string
  name: string
  role: Role
  department: string
  email?: string | null
  organizationId?: string | null
  organizationSlug?: string | null
  organizationName?: string | null
  /** 演示模式下的角色仅控制界面与 Mock 权限，不代表真实后端身份。 */
  isDemo: boolean
}

/** GET /api/v1/auth/me 的响应。 */
export interface AuthUserView {
  user_id: string
  organization_id: string
  role: Role
  email: string | null
}

export interface LoginInput {
  email: string
  password: string
  organization_slug: string
}

export interface TokenResponse {
  access_token: string
  token_type: 'bearer'
  expires_in: number
}

export interface CreateUserInput {
  email: string
  password: string
  role: Role
}

export interface AuthUserListItem extends AuthUserView {
  is_active: boolean
}

export interface DocumentReaderList {
  document_id: string
  reader_ids: string[]
}

export type DocumentStatus =
  | 'pending'
  | 'processing'
  | 'indexed'
  | 'failed'
  | 'deleting'
  | 'deleted'

/** GET /api/v1/documents/ 与 /{document_id} 的响应。 */
export interface DocumentItem {
  document_id: string
  filename: string
  /** 真实 API 出于安全考虑不再返回服务器路径。 */
  file_path?: string
  file_size: number
  status: DocumentStatus | string
  total_chunks: number
  error_message?: string | null
  created_at: string
  updated_at: string
  /** 后端当前没有版本字段；Mock 会提供，真实模式为 undefined。 */
  version?: string
  owner_id?: string | null
  access?: 'owner' | 'admin' | 'shared' | null
  can_share?: boolean
  can_delete?: boolean
}

export interface DocumentChunk {
  chunk_id: string
  content: string
  metadata: Record<string, unknown>
}

export interface DocumentChunksResponse {
  document_id: string
  total_chunks: number
  chunks: DocumentChunk[]
}

export interface UploadResult {
  document_id: string
  filename: string
  status: 'pending' | 'duplicate' | string
  total_chunks?: number
}

/** Chat 响应中的引用来源（后端只返回检索元数据，不含片段正文）。 */
export interface ChatSource {
  document_id: string | null
  chunk_id: string | null
  source: string | null
  page_number: number | null
  dense_score: number | null
  dense_rank: number | null
  bm25_score: number | null
  bm25_rank: number | null
  rrf_score: number | null
  rerank_score: number | null
  /** 以下为 Mock 补充字段；真实模式通过 Chunk 接口补齐。 */
  content?: string
  filename?: string
  version?: string
}

export interface RetrievalMetadata {
  strategy: string
  dense_k: number
  bm25_k: number
  top_k: number
  rrf_k: number
  rerank: boolean
  index_version?: string | null
  cached?: boolean
  multi_query?: boolean
  queries?: string[]
  retrieval_skipped?: boolean
  route_mode?: string | null
  route_selected?: string | null
  route_method?: string | null
  route_reason?: string | null
  route_fallback?: boolean
  graph_path_count?: number
  [key: string]: unknown
}

export interface ChatMetadata {
  rag_type: 'basic' | 'agentic'
  search_query: string
  retrieval_retries: number
  generation_retries: number
  is_relevant: boolean | null
  is_grounded: boolean | null
  duration_ms: number
  retrieval: RetrievalMetadata
  intent?: string | null
  router_method?: string | null
  intent_reason?: string | null
  conversation_id?: string | null
  trace_id?: string | null
}

/** POST /api/v1/chat 的响应。 */
export interface ChatResponse {
  question: string
  answer: string
  sources: ChatSource[]
  metadata: ChatMetadata
}

export interface ChatOptions {
  conversationId?: string | null
  strategy?: 'dense' | 'hybrid'
  topK?: number
  rerank?: boolean
  retrievalMode?: 'auto' | 'hybrid' | 'graph'
  useMultiQuery?: boolean
}

/** 受控删除工具状态机。 */
export type ToolOperationStatus =
  | 'pending_confirmation'
  | 'executing'
  | 'executed'
  | 'failed'
  | 'expired'

export interface DeletePreview {
  filename?: string | null
  status?: string | null
  total_chunks?: number | null
  effect?: string | null
  [key: string]: unknown
}

export interface ToolOperation {
  operation_id: string
  tool_name: 'delete_document'
  status: ToolOperationStatus
  actor_id: string
  document_id: string
  reason: string
  created_at: string
  expires_at: string
  preview: DeletePreview
  result: Record<string, unknown> | null
  error_type: string | null
  trace_id: string | null
  /** 只在首次申请响应中出现；必须仅保存在内存中，禁止持久化。 */
  confirmation_token?: string | null
}

export type ToolAuditEventName =
  | 'requested'
  | 'confirmed'
  | 'executed'
  | 'failed'
  | 'expired'
  | 'permission_denied'

export interface ToolAuditEvent {
  event_id: string
  occurred_at: string
  event: ToolAuditEventName
  operation_id: string | null
  tool_name: string
  actor_hash: string
  outcome: string
  trace_id: string | null
  document_id: string | null
  error_type: string | null
}

export interface EndpointRequestMetric {
  method: string
  path: string
  status_code: number
  count: number
}

export interface TraceSummary {
  trace_id: string
  method: string
  path: string
  status_code: number | null
  status: string
  duration_ms: number | null
  error_type: string | null
  llm_calls: number
  total_tokens: number
  estimated_cost_usd: number
  spans: Array<{
    name: string
    duration_ms: number | null
    status: string
    error_type: string | null
    attributes: Record<string, unknown>
  }>
}

export interface ObservabilitySummary {
  enabled: boolean
  source: string
  requests_total: number
  requests_in_progress: number
  request_errors_total: number
  average_latency_ms: number
  p50_latency_ms: number
  p95_latency_ms: number
  llm_calls_total: number
  llm_errors_total: number
  prompt_tokens_total: number
  completion_tokens_total: number
  total_tokens: number
  estimated_cost_usd: number
  span_total: number
  span_errors_total: number
  endpoint_requests: EndpointRequestMetric[]
  recent_traces: TraceSummary[]
}

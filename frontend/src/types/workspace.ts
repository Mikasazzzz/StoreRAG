import type {
  ChatMetadata,
  ChatSource,
  DataMode,
  DocumentChunksResponse,
  DocumentItem,
  DocumentReaderList,
  ObservabilitySummary,
  ToolAuditEvent,
  ToolOperation,
  UploadResult,
} from '@/types/api'

export interface ChatSendInput {
  question: string
  conversationId?: string | null
  strategy?: 'dense' | 'hybrid'
  topK?: number
  rerank?: boolean
  retrievalMode?: 'auto' | 'hybrid' | 'graph'
  useMultiQuery?: boolean
  signal?: AbortSignal
}

export interface ChatSendResult {
  answer: string
  sources: ChatSource[]
  metadata: ChatMetadata
}

export interface ConversationRecord {
  conversation_id: string
  title: string
  messages: ChatMessage[]
  created_at: string
  updated_at: string
}

export interface ChatStreamHandlers {
  onStart?: (conversationId: string | null) => void
  onToken?: (delta: string) => void
  onAnswer?: (content: string) => void
  onReset?: () => void
  onSources?: (sources: ChatSource[], metadata: ChatMetadata) => void
  onDone?: () => void
}

export interface DeleteRequestInput {
  documentId: string
  reason: string
  idempotencyKey: string
}

/**
 * 前端的数据访问边界。
 * api 实现调用真实 FastAPI；mock 实现只存在于浏览器内存，二者互不混合。
 */
export interface WorkspaceBackend {
  readonly mode: DataMode
  chat: {
    send(input: ChatSendInput): Promise<ChatSendResult>
    stream(input: ChatSendInput, handlers: ChatStreamHandlers): Promise<ChatSendResult>
  }
  conversations: {
    list(limit?: number, offset?: number): Promise<ChatSession[]>
    remove(conversationId: string): Promise<void>
  }
  documents: {
    list(limit?: number, offset?: number): Promise<DocumentItem[]>
    get(documentId: string): Promise<DocumentItem>
    chunks(documentId: string): Promise<DocumentChunksResponse>
    upload(file: File): Promise<UploadResult>
    readers(documentId: string): Promise<DocumentReaderList>
    grantReader(documentId: string, readerId: string): Promise<void>
    revokeReader(documentId: string, readerId: string): Promise<void>
  }
  tools: {
    requestDelete(input: DeleteRequestInput): Promise<ToolOperation>
    confirmDelete(operationId: string, confirmationToken: string): Promise<ToolOperation>
    getOperation(operationId: string): Promise<ToolOperation>
    listAudit(limit?: number): Promise<ToolAuditEvent[]>
  }
  observability: {
    summary(limit?: number): Promise<ObservabilitySummary>
  }
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  createdAt: string
  sources?: ChatSource[]
  metadata?: ChatMetadata
  status: 'loading' | 'streaming' | 'done' | 'error'
  error?: string
  /** 仅供“重试”按钮恢复失败的问题。 */
  retryQuestion?: string
}

export interface ChatSession {
  id: string
  conversationId: string | null
  title: string
  createdAt: string
  updatedAt: string
  messages: ChatMessage[]
}

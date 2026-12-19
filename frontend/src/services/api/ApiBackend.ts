import { appConfig } from '@/config/env'
import { apiRequest } from '@/lib/http'
import { streamChat } from '@/services/api/chatStream'
import type {
  ChatResponse,
  DocumentChunksResponse,
  DocumentItem,
  DocumentReaderList,
  ObservabilitySummary,
  ToolAuditEvent,
  ToolOperation,
  UploadResult,
} from '@/types/api'
import type {
  ChatSendInput,
  ChatSendResult,
  ChatSession,
  ChatStreamHandlers,
  ConversationRecord,
  DeleteRequestInput,
  WorkspaceBackend,
} from '@/types/workspace'

/** 真实 FastAPI 后端实现。所有路径均来自仓库中的实际路由。 */
export class ApiBackend implements WorkspaceBackend {
  readonly mode = 'api' as const

  chat = {
    send: async (input: ChatSendInput): Promise<ChatSendResult> => {
      const body: Record<string, unknown> = {
        question: input.question,
        top_k: input.topK ?? 3,
      }
      if (input.conversationId) body.conversation_id = input.conversationId
      if (input.strategy) body.strategy = input.strategy
      if (input.rerank !== undefined) body.rerank = input.rerank
      if (input.retrievalMode) body.retrieval_mode = input.retrievalMode
      if (input.useMultiQuery !== undefined) body.use_multi_query = input.useMultiQuery

      const response = await apiRequest<ChatResponse>('/api/v1/chat', {
        method: 'POST',
        body,
        signal: input.signal,
        timeoutMs: appConfig.chatTimeoutMs,
      })

      return {
        answer: response.answer,
        sources: response.sources ?? [],
        metadata: response.metadata,
      }
    },

    stream: (input: ChatSendInput, handlers: ChatStreamHandlers) =>
      streamChat(input, handlers),
  }

  conversations = {
    list: async (limit = 200, offset = 0): Promise<ChatSession[]> => {
      const records = await apiRequest<ConversationRecord[]>(
        `/api/v1/conversations?limit=${limit}&offset=${offset}`,
      )
      return records.map((record) => ({
        id: record.conversation_id,
        conversationId: record.conversation_id,
        title: record.title,
        createdAt: record.created_at,
        updatedAt: record.updated_at,
        messages: record.messages,
      }))
    },

    remove: async (conversationId: string): Promise<void> => {
      await apiRequest<null>(
        `/api/v1/conversations/${encodeURIComponent(conversationId)}`,
        { method: 'DELETE' },
      )
    },
  }

  documents = {
    list: (limit = 50, offset = 0) =>
      apiRequest<DocumentItem[]>(
        `/api/v1/documents/?limit=${encodeURIComponent(String(limit))}&offset=${encodeURIComponent(String(offset))}`,
      ),

    get: (documentId: string) =>
      apiRequest<DocumentItem>(`/api/v1/documents/${encodeURIComponent(documentId)}`),

    chunks: (documentId: string) =>
      apiRequest<DocumentChunksResponse>(
        `/api/v1/documents/${encodeURIComponent(documentId)}/chunks`,
      ),

    upload: (file: File) => {
      const formData = new FormData()
      formData.append('file', file)
      return apiRequest<UploadResult>('/api/v1/documents/upload', {
        method: 'POST',
        formData,
        timeoutMs: 60_000,
      })
    },

    readers: (documentId: string) =>
      apiRequest<DocumentReaderList>(
        `/api/v1/documents/${encodeURIComponent(documentId)}/readers`,
      ),

    grantReader: (documentId: string, readerId: string) =>
      apiRequest<void>(
        `/api/v1/documents/${encodeURIComponent(documentId)}/readers/${encodeURIComponent(readerId)}`,
        { method: 'POST' },
      ),

    revokeReader: (documentId: string, readerId: string) =>
      apiRequest<void>(
        `/api/v1/documents/${encodeURIComponent(documentId)}/readers/${encodeURIComponent(readerId)}`,
        { method: 'DELETE' },
      ),
  }

  tools = {
    requestDelete: (input: DeleteRequestInput) =>
      apiRequest<ToolOperation>('/api/v1/tools/documents/delete/request', {
        method: 'POST',
        body: {
          document_id: input.documentId,
          reason: input.reason,
          idempotency_key: input.idempotencyKey,
        },
      }),

    confirmDelete: (operationId: string, confirmationToken: string) =>
      apiRequest<ToolOperation>(
        `/api/v1/tools/operations/${encodeURIComponent(operationId)}/confirm`,
        {
          method: 'POST',
          body: { confirmation_token: confirmationToken },
        },
      ),

    getOperation: (operationId: string) =>
      apiRequest<ToolOperation>(
        `/api/v1/tools/operations/${encodeURIComponent(operationId)}`,
      ),

    listAudit: (limit = 50) =>
      apiRequest<ToolAuditEvent[]>(`/api/v1/tools/audit?limit=${limit}`),
  }

  observability = {
    summary: (limit = 20) =>
      apiRequest<ObservabilitySummary>(`/api/v1/observability/summary?limit=${limit}`),
  }
}

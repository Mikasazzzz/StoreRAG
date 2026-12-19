import type { Role } from '@/types/api'
import type {
  ChatSendInput,
  ChatSendResult,
  ChatSession,
  ChatStreamHandlers,
  DeleteRequestInput,
  WorkspaceBackend,
} from '@/types/workspace'
import type { ToolOperation, UploadResult } from '@/types/api'
import { ApiError } from '@/lib/http'
import { randomId } from '@/lib/id'
import {
  buildMockAnswer,
  MOCK_AUDIT_EVENTS,
  MOCK_CHUNKS,
  MOCK_DOCUMENTS,
  MOCK_OBSERVABILITY_SUMMARY,
} from './mockData'

export interface MockBackendOptions {
  latencyMs?: number
  chatLatencyMs?: number
  now?: () => number
  confirmationTtlMs?: number
  role?: Role
  simulateProcessing?: boolean
}

interface MockConversation {
  lastTopic: 'refund' | 'cleaning' | 'training' | 'other' | null
  turns: number
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function httpError(status: number, detail: string): ApiError {
  return new ApiError(detail, { status, kind: 'http', detail })
}

function operationId(): string {
  return randomId().replace(/-/g, '').slice(0, 12)
}

function conversationId(): string {
  return randomId().replace(/-/g, '').slice(0, 32)
}

/**
 * 纯浏览器内存的演示后端。
 * 所有写操作只影响本页内存，不发出真实网络请求，也不持久化确认令牌。
 */
export class MockBackend implements WorkspaceBackend {
  readonly mode = 'mock' as const

  private documentStore = MOCK_DOCUMENTS.map((doc) => ({ ...doc }))
  private readersByDocument = new Map<string, Set<string>>([
    ['8c5b1a6f9f9d4e85a245c7880f7a48b2', new Set(['demo-viewer-01'])],
    ['a1f4c2d8e6b94f0a9c3d7e5b2f8a1c64', new Set(['demo-viewer-01'])],
    ['b7e2d9c4a6f14e8b9d0c3a5e7f2b6c81', new Set(['demo-viewer-01'])],
    ['c3d8e1f7a2b94c6e8d5f0a1b7e3c9d42', new Set(['demo-viewer-01'])],
  ])
  private operations = new Map<string, ToolOperation>()
  private idempotency = new Map<
    string,
    { operationId: string; fingerprint: string }
  >()
  private confirmationTokens = new Map<string, string>()
  private audit = MOCK_AUDIT_EVENTS.map((event) => ({ ...event }))
  private conversationMemory = new Map<string, MockConversation>()
  private demoRole: Role
  private demoUserId: string
  private readonly latencyMs: number
  private readonly chatLatencyMs: number
  private readonly now: () => number
  private readonly confirmationTtlMs: number
  private readonly simulateProcessing: boolean

  constructor(options: MockBackendOptions = {}) {
    this.latencyMs = options.latencyMs ?? 260
    this.chatLatencyMs = options.chatLatencyMs ?? 900
    this.now = options.now ?? (() => Date.now())
    this.confirmationTtlMs = options.confirmationTtlMs ?? 5 * 60_000
    this.simulateProcessing = options.simulateProcessing ?? true
    this.demoRole = options.role ?? 'editor'
    this.demoUserId = this.userIdForRole(this.demoRole)
  }

  private userIdForRole(role: Role): string {
    if (role === 'admin') return 'demo-admin-01'
    if (role === 'editor') return 'demo-editor-01'
    return 'demo-viewer-01'
  }

  setDemoRole(role: Role): void {
    this.demoRole = role
    this.demoUserId = this.userIdForRole(role)
  }

  getDemoRole(): Role {
    return this.demoRole
  }

  private wait(ms: number, signal?: AbortSignal): Promise<void> {
    if (ms <= 0) return Promise.resolve()
    return new Promise((resolve, reject) => {
      const timer = window.setTimeout(done, ms)
      const onAbort = () => {
        window.clearTimeout(timer)
        reject(new DOMException('Aborted', 'AbortError'))
      }
      function done() {
        signal?.removeEventListener('abort', onAbort)
        resolve()
      }
      if (signal?.aborted) {
        onAbort()
        return
      }
      signal?.addEventListener('abort', onAbort, { once: true })
    })
  }

  private requireEditor(): void {
    if (this.demoRole !== 'editor' && this.demoRole !== 'admin') {
      this.pushAudit('permission_denied', null, 'role 无删除权限', null, 'ToolPermissionError')
      throw httpError(403, '当前角色无权执行该工具操作')
    }
  }

  private canReadDocument(documentId: string): boolean {
    if (this.demoRole === 'admin' || this.demoRole === 'editor') return true
    return this.readersByDocument.get(documentId)?.has(this.demoUserId) ?? false
  }

  private requireReadableDocument(documentId: string) {
    const doc = this.documentStore.find((item) => item.document_id === documentId)
    if (!doc || !this.canReadDocument(documentId)) {
      throw httpError(404, '文档不存在')
    }
    return doc
  }

  private pushAudit(
    event: 'requested' | 'confirmed' | 'executed' | 'failed' | 'expired' | 'permission_denied',
    operationIdValue: string | null,
    outcome: string,
    documentId: string | null,
    errorType: string | null = null,
  ): void {
    this.audit.unshift({
      event_id: randomId(),
      occurred_at: new Date(this.now()).toISOString(),
      event,
      operation_id: operationIdValue,
      tool_name: 'delete_document',
      actor_hash: this.demoRole === 'admin' ? 'admin-demo-hash' : 'editor-demo-hash',
      outcome,
      trace_id: `tr-mock-${randomId().slice(0, 6)}`,
      document_id: documentId,
      error_type: errorType,
    })
  }

  private publicOperation(operation: ToolOperation, includeToken = false): ToolOperation {
    const copy = clone(operation)
    copy.confirmation_token = includeToken
      ? (this.confirmationTokens.get(operation.operation_id) ?? null)
      : null
    return copy
  }

  chat = {
    send: async (input: ChatSendInput): Promise<ChatSendResult> => {      const question = input.question.trim()
      if (!question) throw httpError(422, '问题不能为空')

      const id = input.conversationId || conversationId()
      const existing = this.conversationMemory.get(id)
      const previousTopic = existing?.lastTopic ?? null
      const result = buildMockAnswer(question, previousTopic)

      await this.wait(this.chatLatencyMs, input.signal)

      this.conversationMemory.set(id, {
        lastTopic: result.topic,
        turns: (existing?.turns ?? 0) + 1,
      })

      return {
        answer: result.answer,
        sources: clone(result.sources),
        metadata: {
          rag_type: 'agentic',
          search_query: question,
          retrieval_retries: 0,
          generation_retries: 0,
          is_relevant: result.topic !== 'other',
          is_grounded: result.topic !== 'other',
          duration_ms: this.chatLatencyMs + question.length * 4,
          retrieval: {
            strategy: 'dense',
            dense_k: 10,
            bm25_k: 10,
            top_k: 3,
            rrf_k: 60,
            rerank: false,
            cached: false,
            multi_query: false,
            queries: [question],
            retrieval_skipped: result.topic === 'other',
            route_mode: 'auto',
            route_selected: 'hybrid',
            route_method: 'llm',
            route_reason: '演示模式：根据问题类型选择门店制度文档',
            route_fallback: false,
          },
          intent: result.topic === 'other' ? 'clarification' : 'knowledge_query',
          router_method: 'mock',
          intent_reason: '演示模式下的确定性意图匹配',
          conversation_id: id,
          trace_id: `tr-mock-${randomId().slice(0, 8)}`,
        },
      }
    },

    stream: async (
      input: ChatSendInput,
      handlers: ChatStreamHandlers,
    ): Promise<ChatSendResult> => {
      const result = await this.chat.send(input)
      handlers.onStart?.(result.metadata.conversation_id ?? null)

      const text = result.answer
      let offset = 0
      while (offset < text.length) {
        const next = Math.min(text.length, offset + 16)
        await this.wait(24, input.signal)
        handlers.onToken?.(text.slice(offset, next))
        offset = next
      }

      handlers.onSources?.(result.sources, result.metadata)
      handlers.onDone?.()
      return result
    },
  }

  conversations = {
    list: async (): Promise<ChatSession[]> => [],
    remove: async (): Promise<void> => undefined,
  }

  documents = {
    list: async (limit = 50, offset = 0) => {
      await this.wait(this.latencyMs)
      return clone(
        [...this.documentStore]
          .filter((document) => this.canReadDocument(document.document_id))
          .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
          .slice(offset, offset + limit),
      )
    },

    get: async (documentId: string) => {
      await this.wait(this.latencyMs)
      return clone(this.requireReadableDocument(documentId))
    },

    chunks: async (documentId: string) => {
      await this.wait(this.latencyMs)
      const doc = this.requireReadableDocument(documentId)
      const chunks = MOCK_CHUNKS[documentId] ?? []
      return {
        document_id: documentId,
        total_chunks: doc.total_chunks,
        chunks: clone(chunks),
      }
    },

    upload: async (file: File): Promise<UploadResult> => {
      await this.wait(this.latencyMs * 2)
      if (this.demoRole !== 'editor' && this.demoRole !== 'admin') {
        throw httpError(403, '当前用户无权上传文档')
      }
      const duplicate = this.documentStore.find(
        (doc) => doc.filename === file.name && doc.status === 'indexed',
      )
      if (duplicate) {
        return {
          document_id: duplicate.document_id,
          filename: duplicate.filename,
          status: 'duplicate',
          total_chunks: duplicate.total_chunks,
        }
      }

      const id = randomId().replace(/-/g, '').slice(0, 32)
      const nowIso = new Date(this.now()).toISOString()
      this.documentStore.unshift({
        document_id: id,
        filename: file.name,
        file_path: `knowledge/上传待解析/${file.name}`,
        file_size: file.size,
        status: 'pending',
        total_chunks: 0,
        error_message: null,
        created_at: nowIso,
        updated_at: nowIso,
        version: '待解析',
      })

      if (this.simulateProcessing) {
        window.setTimeout(() => {
          const target = this.documentStore.find((doc) => doc.document_id === id)
          if (!target || target.status !== 'pending') return
          target.status = 'processing'
          target.updated_at = new Date(this.now()).toISOString()
        }, 4_000)
        window.setTimeout(() => {
          const target = this.documentStore.find((doc) => doc.document_id === id)
          if (!target || target.status !== 'processing') return
          target.status = 'indexed'
          target.total_chunks = 12
          target.updated_at = new Date(this.now()).toISOString()
        }, 9_000)
      }

      return { document_id: id, filename: file.name, status: 'pending' }
    },

    readers: async (documentId: string) => {
      await this.wait(this.latencyMs)
      this.requireReadableDocument(documentId)
      if (this.demoRole === 'viewer') {
        throw httpError(403, '当前角色无权管理文档共享')
      }
      return {
        document_id: documentId,
        reader_ids: [...(this.readersByDocument.get(documentId) ?? [])].sort(),
      }
    },

    grantReader: async (documentId: string, readerId: string) => {
      await this.wait(this.latencyMs)
      this.requireReadableDocument(documentId)
      if (this.demoRole === 'viewer') {
        throw httpError(403, '当前角色无权管理文档共享')
      }
      if (!readerId.trim()) throw httpError(422, '读者 ID 不能为空')
      const readers = this.readersByDocument.get(documentId) ?? new Set<string>()
      readers.add(readerId.trim())
      this.readersByDocument.set(documentId, readers)
    },

    revokeReader: async (documentId: string, readerId: string) => {
      await this.wait(this.latencyMs)
      this.requireReadableDocument(documentId)
      if (this.demoRole === 'viewer') {
        throw httpError(403, '当前角色无权管理文档共享')
      }
      this.readersByDocument.get(documentId)?.delete(readerId)
    },
  }

  tools = {
    requestDelete: async (input: DeleteRequestInput): Promise<ToolOperation> => {
      await this.wait(this.latencyMs)
      this.requireEditor()

      if (!/^[A-Za-z0-9._:-]{8,128}$/.test(input.idempotencyKey)) {
        throw httpError(422, '幂等键格式无效')
      }
      if (input.reason.trim().length < 3) {
        throw httpError(422, '删除原因至少需要 3 个字符')
      }

      const fingerprint = `${input.documentId}|${input.reason.trim()}`
      const existing = this.idempotency.get(input.idempotencyKey)
      if (existing) {
        if (existing.fingerprint !== fingerprint) {
          throw httpError(409, '幂等键已用于不同的删除请求')
        }
        const op = this.operations.get(existing.operationId)
        if (op) {
          // 与真实后端一致：重试复用操作，但不再返回一次性确认令牌。
          return this.publicOperation(op, false)
        }
      }

      const doc = this.documentStore.find((item) => item.document_id === input.documentId)
      if (!doc) throw httpError(404, '文档不存在')
      if (doc.status !== 'indexed' && doc.status !== 'deleting') {
        throw httpError(409, '当前文档状态不允许申请删除')
      }

      const now = this.now()
      const id = operationId()
      const token = randomId()
      const operation: ToolOperation = {
        operation_id: id,
        tool_name: 'delete_document',
        status: 'pending_confirmation',
        actor_id: this.demoUserId,
        document_id: input.documentId,
        reason: input.reason.trim(),
        created_at: new Date(now).toISOString(),
        expires_at: new Date(now + this.confirmationTtlMs).toISOString(),
        preview: {
          filename: doc.filename,
          status: doc.status,
          total_chunks: doc.total_chunks,
          effect: '删除 FAISS Chunk、原始文件并软删除数据库记录',
        },
        result: null,
        error_type: null,
        trace_id: `tr-mock-${randomId().slice(0, 8)}`,
      }

      this.operations.set(id, operation)
      this.confirmationTokens.set(id, token)
      this.idempotency.set(input.idempotencyKey, { operationId: id, fingerprint })
      this.pushAudit('requested', id, 'pending_confirmation', input.documentId)

      return this.publicOperation(operation, true)
    },

    confirmDelete: async (
      operationIdValue: string,
      confirmationToken: string,
    ): Promise<ToolOperation> => {
      await this.wait(this.latencyMs * 2)
      this.requireEditor()

      const operation = this.operations.get(operationIdValue)
      if (!operation) throw httpError(404, '操作不存在')
      if (operation.actor_id !== this.demoUserId) {
        throw httpError(403, '不能确认其他用户的操作')
      }
      if (operation.status === 'executed') {
        return this.publicOperation(operation)
      }
      if (operation.status === 'failed') throw httpError(409, '该操作已经失败')
      if (operation.status === 'expired') throw httpError(410, '确认窗口已经过期')
      if (operation.status !== 'pending_confirmation') {
        throw httpError(409, '操作正在执行或状态不允许确认')
      }

      if (this.now() >= Date.parse(operation.expires_at)) {
        operation.status = 'expired'
        this.pushAudit('expired', operationIdValue, 'expired', operation.document_id)
        throw httpError(410, '确认窗口已经过期')
      }

      if (this.confirmationTokens.get(operationIdValue) !== confirmationToken) {
        this.pushAudit(
          'permission_denied',
          operationIdValue,
          'invalid_confirmation_token',
          operation.document_id,
          'ToolPermissionError',
        )
        throw httpError(403, '确认令牌无效')
      }

      operation.status = 'executing'
      this.pushAudit('confirmed', operationIdValue, 'executing', operation.document_id)

      const doc = this.documentStore.find((item) => item.document_id === operation.document_id)
      if (!doc) {
        operation.status = 'failed'
        operation.error_type = 'ValueError'
        this.pushAudit('failed', operationIdValue, '文档不存在', operation.document_id, 'ValueError')
        throw httpError(500, '确认后的删除操作执行失败')
      }

      const deletedChunks = doc.total_chunks
      doc.status = 'deleted'
      doc.total_chunks = 0
      doc.updated_at = new Date(this.now()).toISOString()
      operation.status = 'executed'
      operation.result = {
        document_id: doc.document_id,
        filename: doc.filename,
        status: 'deleted',
        deleted_chunks: deletedChunks,
      }
      this.pushAudit('executed', operationIdValue, 'executed', operation.document_id)
      this.confirmationTokens.delete(operationIdValue)

      return this.publicOperation(operation)
    },

    getOperation: async (operationIdValue: string): Promise<ToolOperation> => {
      await this.wait(this.latencyMs)
      const operation = this.operations.get(operationIdValue)
      if (!operation) throw httpError(404, '操作不存在')
      if (operation.actor_id !== this.demoUserId) {
        throw httpError(403, '不能查看其他用户的操作')
      }
      return this.publicOperation(operation)
    },

    listAudit: async (limit = 50) => {
      await this.wait(this.latencyMs)
      if (this.demoRole !== 'admin') {
        this.pushAudit('permission_denied', null, 'role 无审计查看权限', null, 'ToolPermissionError')
        throw httpError(403, '当前角色无权查看审计记录')
      }
      return clone(this.audit.slice(0, limit))
    },
  }

  observability = {
    summary: async (limit = 20) => {
      await this.wait(this.latencyMs)
      if (this.demoRole !== 'admin') {
        throw httpError(403, '当前角色无权查看运行指标')
      }
      const summary = clone(MOCK_OBSERVABILITY_SUMMARY)
      summary.recent_traces = summary.recent_traces.slice(0, limit)
      return summary
    },
  }
}

import { describe, expect, it } from 'vitest'
import { MockBackend } from './MockBackend'
import { ApiError } from '@/lib/http'

const INDEXED_DOC = '8c5b1a6f9f9d4e85a245c7880f7a48b2'

function makeBackend(role: 'viewer' | 'editor' | 'admin' = 'editor') {
  return new MockBackend({
    role,
    latencyMs: 0,
    chatLatencyMs: 0,
    simulateProcessing: false,
  })
}

describe('MockBackend chat', () => {
  it('reuses the returned conversation_id for follow-up questions', async () => {
    const backend = makeBackend()
    const first = await backend.chat.send({ question: '顾客没有小票，可以申请退款吗？' })
    const conversationId = first.metadata.conversation_id

    expect(conversationId).toMatch(/^[a-f0-9]{32}$/)
    expect(first.sources.length).toBeGreaterThan(0)
    expect(first.answer).toContain('没有小票并不等于不能退款')

    const second = await backend.chat.send({
      question: '现金支付且没有凭证怎么办？',
      conversationId: conversationId ?? undefined,
    })

    expect(second.metadata.conversation_id).toBe(conversationId)
    expect(second.answer).toContain('24 小时')
    expect(second.sources[0].content).toBeTruthy()
  })

  it('returns a grounded fallback when no SOP matches', async () => {
    const backend = makeBackend()
    const result = await backend.chat.send({ question: '明天上海会下雨吗？' })
    expect(result.sources).toHaveLength(0)
    expect(result.metadata.is_grounded).toBe(false)
    expect(result.answer).toContain('暂时没有')
  })
})

describe('MockBackend controlled delete', () => {
  it('creates a preview, reuses the operation on idempotent retry, and only deletes after confirm', async () => {
    const backend = makeBackend('editor')
    const before = await backend.documents.get(INDEXED_DOC)
    expect(before.status).toBe('indexed')

    const request = {
      documentId: INDEXED_DOC,
      reason: '制度已过期，申请移除',
      idempotencyKey: 'delete.test.intent.0001',
    }

    const operation = await backend.tools.requestDelete(request)
    expect(operation.status).toBe('pending_confirmation')
    expect(operation.confirmation_token).toBeTruthy()
    expect(operation.preview.total_chunks).toBe(before.total_chunks)

    // 申请阶段绝不能删除文档。
    expect((await backend.documents.get(INDEXED_DOC)).status).toBe('indexed')

    const retry = await backend.tools.requestDelete(request)
    expect(retry.operation_id).toBe(operation.operation_id)
    // 真实后端在幂等重放时不会再次返回一次性令牌。
    expect(retry.confirmation_token).toBeNull()

    await expect(
      backend.tools.confirmDelete(operation.operation_id, 'invalid-token-value-123456'),
    ).rejects.toMatchObject({ status: 403 })

    const executed = await backend.tools.confirmDelete(
      operation.operation_id,
      operation.confirmation_token ?? '',
    )
    expect(executed.status).toBe('executed')
    expect((await backend.documents.get(INDEXED_DOC)).status).toBe('deleted')

    // 重复确认返回原结果，不会重复删除。
    const repeated = await backend.tools.confirmDelete(
      operation.operation_id,
      operation.confirmation_token ?? '',
    )
    expect(repeated.status).toBe('executed')

    // 相同幂等键携带不同参数应冲突。
    await expect(
      backend.tools.requestDelete({
        ...request,
        reason: '另一个不同的删除原因',
      }),
    ).rejects.toMatchObject({ status: 409 })
  })

  it('rejects delete requests from viewer role', async () => {
    const backend = makeBackend('viewer')
    await expect(
      backend.tools.requestDelete({
        documentId: INDEXED_DOC,
        reason: '文档过期',
        idempotencyKey: 'delete.test.viewer.0001',
      }),
    ).rejects.toMatchObject({ status: 403 })
  })

  it('marks the operation expired and returns 410 after the window closes', async () => {
    const backend = new MockBackend({
      role: 'editor',
      latencyMs: 0,
      chatLatencyMs: 0,
      simulateProcessing: false,
      confirmationTtlMs: 30,
    })

    const operation = await backend.tools.requestDelete({
      documentId: INDEXED_DOC,
      reason: '文档过期',
      idempotencyKey: 'delete.test.expiry.0001',
    })

    await new Promise((resolve) => window.setTimeout(resolve, 45))

    await expect(
      backend.tools.confirmDelete(operation.operation_id, operation.confirmation_token ?? ''),
    ).rejects.toMatchObject({ status: 410 })

    const after = await backend.tools.getOperation(operation.operation_id)
    expect(after.status).toBe('expired')
    expect((await backend.documents.get(INDEXED_DOC)).status).toBe('indexed')
  })

  it('limits viewer to shared documents', async () => {
    const backend = makeBackend('viewer')
    const docs = await backend.documents.list()
    expect(docs.length).toBeGreaterThan(0)
    expect(docs.every((doc) => ['indexed', 'processing'].includes(doc.status))).toBe(true)
    await expect(
      backend.documents.get('e5b3a9d1c7f24e6b8a0c2d4f6e8b1a35'),
    ).rejects.toMatchObject({ status: 404 })
  })

  it('limits audit access to administrators', async () => {
    const editorBackend = makeBackend('editor')
    await expect(editorBackend.tools.listAudit()).rejects.toBeInstanceOf(ApiError)

    const adminBackend = makeBackend('admin')
    const events = await adminBackend.tools.listAudit()
    expect(events.length).toBeGreaterThan(0)
    expect(events[0]).toHaveProperty('event_id')
  })
})

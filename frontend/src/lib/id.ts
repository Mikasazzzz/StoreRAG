export function randomId(): string {
  if (typeof globalThis.crypto?.randomUUID === 'function') {
    return globalThis.crypto.randomUUID()
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`
}

export function createSessionId(): string {
  return `session-${randomId()}`
}

export function createMessageId(role: 'user' | 'assistant'): string {
  return `${role}-${randomId()}`
}

/**
 * 每次“新的删除意图”生成一个幂等键。
 * 同一个意图内的所有网络重试复用此值；取消或重新发起才生成新键。
 * 只允许 [A-Za-z0-9._:-]，长度 8-128，满足后端校验。
 */
export function createDeleteIdempotencyKey(documentId: string): string {
  const safeDocId = documentId.replace(/[^A-Za-z0-9_-]/g, '').slice(0, 40)
  return `delete.${safeDocId}.${randomId()}`.slice(0, 128)
}

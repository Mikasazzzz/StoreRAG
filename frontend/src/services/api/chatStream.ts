import { appConfig } from '@/config/env'
import { ApiError } from '@/lib/http'
import { getAccessToken, notifyUnauthorized } from '@/lib/authToken'
import type { ChatMetadata, ChatSource } from '@/types/api'
import type {
  ChatSendInput,
  ChatSendResult,
  ChatStreamHandlers,
} from '@/types/workspace'

interface SsePayload {
  type?: string
  conversation_id?: string
  delta?: string
  content?: string
  sources?: ChatSource[]
  metadata?: ChatMetadata
  status?: number
  message?: string
}

function parseErrorDetail(raw: string): string {
  try {
    const payload = JSON.parse(raw) as { detail?: unknown }
    if (typeof payload.detail === 'string') return payload.detail
    if (payload.detail && typeof payload.detail === 'object') {
      const value = payload.detail as { message?: unknown }
      if (typeof value.message === 'string') return value.message
    }
  } catch {
    // fall through
  }
  return raw.slice(0, 200) || '流式请求失败'
}

/**
 * 用 fetch + ReadableStream 消费 SSE。
 * 不使用 EventSource，因为聊天是 POST，且需要 Authorization 头。
 */
export async function streamChat(
  input: ChatSendInput,
  handlers: ChatStreamHandlers = {},
): Promise<ChatSendResult> {
  const controller = new AbortController()
  let timedOut = false
  const timer = window.setTimeout(() => {
    timedOut = true
    controller.abort()
  }, appConfig.chatTimeoutMs)

  const forwardAbort = () => controller.abort()
  input.signal?.addEventListener('abort', forwardAbort, { once: true })

  const url = `${appConfig.apiBaseUrl}/api/v1/chat/stream`
  const headers: Record<string, string> = {
    Accept: 'text/event-stream',
    'Content-Type': 'application/json',
  }
  const token = getAccessToken()
  if (token) headers.Authorization = `Bearer ${token}`

  let answer = ''
  let sources: ChatSource[] = []
  let metadata: ChatMetadata | null = null
  let startedConversationId: string | null = null
  let finished = false

  try {
    const response = await fetch(url, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        question: input.question,
        top_k: input.topK ?? 3,
        ...(input.conversationId ? { conversation_id: input.conversationId } : {}),
        ...(input.strategy ? { strategy: input.strategy } : {}),
        ...(input.rerank !== undefined ? { rerank: input.rerank } : {}),
        ...(input.retrievalMode ? { retrieval_mode: input.retrievalMode } : {}),
        ...(input.useMultiQuery !== undefined
          ? { use_multi_query: input.useMultiQuery }
          : {}),
      }),
      signal: controller.signal,
    })

    if (!response.ok) {
      const raw = await response.text()
      if (response.status === 401) notifyUnauthorized()
      throw new ApiError(parseErrorDetail(raw), {
        status: response.status,
        kind: 'http',
        detail: parseErrorDetail(raw),
      })
    }

    const reader = response.body?.getReader()
    if (!reader) {
      throw new ApiError('流式响应不可读取', {
        kind: 'invalid-response',
        detail: 'response.body 为空',
      })
    }

    const decoder = new TextDecoder()
    let buffer = ''

    const handlePayload = (payload: SsePayload) => {
      switch (payload.type) {
        case 'start':
          startedConversationId = payload.conversation_id ?? null
          handlers.onStart?.(startedConversationId)
          break
        case 'token':
          if (payload.delta) {
            answer += payload.delta
            handlers.onToken?.(payload.delta)
          }
          break
        case 'answer':
          answer = payload.content ?? ''
          handlers.onAnswer?.(answer)
          break
        case 'replace':
          answer = payload.content ?? ''
          handlers.onAnswer?.(answer)
          break
        case 'reset':
          answer = ''
          handlers.onReset?.()
          break
        case 'sources':
          sources = payload.sources ?? []
          metadata = payload.metadata ?? null
          if (metadata) handlers.onSources?.(sources, metadata)
          break
        case 'done':
          finished = true
          handlers.onDone?.()
          break
        case 'error':
          throw new ApiError(payload.message ?? '流式问答失败', {
            status: payload.status ?? 500,
            kind: 'http',
            detail: payload.message ?? '流式问答失败',
          })
        default:
          break
      }
    }

    while (!finished) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      buffer = buffer.replace(/\r\n/g, '\n')
      let boundary = buffer.indexOf('\n\n')
      while (boundary >= 0) {
        const block = buffer.slice(0, boundary)
        buffer = buffer.slice(boundary + 2)
        const data = block
          .split('\n')
          .filter((line) => line.startsWith('data:'))
          .map((line) => line.slice(5).trim())
          .join('')
        if (data) {
          handlePayload(JSON.parse(data) as SsePayload)
        }
        boundary = buffer.indexOf('\n\n')
      }
    }

    const resolvedMetadata = metadata as ChatMetadata | null
    if (!resolvedMetadata) {
      throw new ApiError('流式响应缺少元数据', {
        kind: 'invalid-response',
        detail: '未收到 sources 事件',
      })
    }

    return {
      answer,
      sources,
      metadata: {
        ...resolvedMetadata,
        conversation_id:
          resolvedMetadata.conversation_id ??
          startedConversationId ??
          input.conversationId ??
          null,
      },
    }
  } catch (error) {
    if (error instanceof ApiError) throw error
    if (timedOut) {
      throw new ApiError('回答超时，请稍后重试', {
        kind: 'timeout',
        detail: `超过 ${Math.round(appConfig.chatTimeoutMs / 1000)} 秒未完成`,
      })
    }
    if (input.signal?.aborted) {
      throw new ApiError('请求已取消', { kind: 'aborted', detail: '用户取消了本次请求' })
    }
    throw new ApiError('流式连接中断，请重试', {
      kind: 'network',
      detail: error instanceof Error ? error.message : String(error),
    })
  } finally {
    window.clearTimeout(timer)
    input.signal?.removeEventListener('abort', forwardAbort)
  }
}

import { act, renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { useChatSessions } from './useChatSessions'
import type { ChatMetadata } from '@/types/api'
import type { ChatSendResult, WorkspaceBackend } from '@/types/workspace'

const metadata: ChatMetadata = {
  rag_type: 'agentic',
  search_query: 'test',
  retrieval_retries: 0,
  generation_retries: 0,
  is_relevant: true,
  is_grounded: true,
  duration_ms: 12,
  retrieval: {
    strategy: 'dense',
    dense_k: 10,
    bm25_k: 10,
    top_k: 3,
    rrf_k: 60,
    rerank: false,
  },
  conversation_id: 'conv-12345678',
  trace_id: 'trace-test',
}

describe('useChatSessions', () => {
  it('persists the backend conversation_id and reuses it on the next question', async () => {
    const send = vi.fn(
      async (input: { question: string }): Promise<ChatSendResult> => ({
        answer: `回答：${input.question}`,
        sources: [],
        metadata,
      }),
    )
    const backend = {
      mode: 'mock',
      chat: {
        send,
        stream: async (
          input: { question: string },
          handlers: {
            onSources?: (sources: ChatSendResult['sources'], metadata: ChatSendResult['metadata']) => void
            onDone?: () => void
          },
        ) => {
          const result = await send(input)
          handlers.onSources?.(result.sources, result.metadata)
          handlers.onDone?.()
          return result
        },
      },
      conversations: {
        list: async () => [],
        remove: async () => undefined,
      },
    } as unknown as WorkspaceBackend

    const { result } = renderHook(() => useChatSessions(backend))

    act(() => {
      result.current.send('第一问')
    })

    await waitFor(() => {
      expect(result.current.isSending).toBe(false)
      expect(result.current.activeSession?.messages).toHaveLength(2)
    })

    expect(result.current.activeSession?.conversationId).toBe('conv-12345678')
    expect(send).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({
        question: '第一问',
        conversationId: null,
      }),
    )

    act(() => {
      result.current.send('第二问')
    })

    await waitFor(() => {
      expect(send).toHaveBeenCalledTimes(2)
      expect(result.current.isSending).toBe(false)
    })

    expect(send).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        question: '第二问',
        conversationId: 'conv-12345678',
      }),
    )
    expect(result.current.activeSession?.messages).toHaveLength(4)
  })
})

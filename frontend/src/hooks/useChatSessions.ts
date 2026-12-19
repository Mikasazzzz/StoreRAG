import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { sessionStorageKey } from '@/config/env'
import { describeError, isApiError } from '@/lib/http'
import { createMessageId, createSessionId } from '@/lib/id'
import { readJson, writeJson } from '@/lib/storage'
import type { ChatMessage, ChatSession, WorkspaceBackend } from '@/types/workspace'

const MAX_SESSIONS = 500
const MAX_LOCAL_SESSIONS = 24
const REMOTE_PAGE_SIZE = 200

function sanitizeSessions(value: unknown): ChatSession[] {
  if (!Array.isArray(value)) return []
  const sessions: ChatSession[] = []

  for (const raw of value) {
    if (!raw || typeof raw !== 'object') continue
    const record = raw as Record<string, unknown>
    if (typeof record.id !== 'string' || !Array.isArray(record.messages)) continue

    const messages: ChatMessage[] = []
    for (const rawMessage of record.messages) {
      if (!rawMessage || typeof rawMessage !== 'object') continue
      const message = rawMessage as Record<string, unknown>
      if (message.role !== 'user' && message.role !== 'assistant') continue
      if (typeof message.content !== 'string') continue

      const status =
        message.status === 'loading' ? 'error' : (message.status as ChatMessage['status'])
      messages.push({
        id: typeof message.id === 'string' ? message.id : createMessageId(message.role),
        role: message.role,
        content: message.content,
        createdAt:
          typeof message.createdAt === 'string'
            ? message.createdAt
            : new Date().toISOString(),
        sources: Array.isArray(message.sources) ? message.sources : undefined,
        metadata:
          message.metadata && typeof message.metadata === 'object'
            ? (message.metadata as ChatMessage['metadata'])
            : undefined,
        status: status === 'done' || status === 'error' ? status : 'error',
        error:
          status === 'error'
            ? typeof message.error === 'string'
              ? message.error
              : '上一次回答未完成，请重新提问'
            : undefined,
        retryQuestion:
          typeof message.retryQuestion === 'string' ? message.retryQuestion : undefined,
      })
    }

    sessions.push({
      id: record.id,
      conversationId:
        typeof record.conversationId === 'string' ? record.conversationId : null,
      title: typeof record.title === 'string' && record.title ? record.title : '新的会话',
      createdAt:
        typeof record.createdAt === 'string' ? record.createdAt : new Date().toISOString(),
      updatedAt:
        typeof record.updatedAt === 'string' ? record.updatedAt : new Date().toISOString(),
      messages,
    })
  }

  return sessions
    .sort((a, b) => Date.parse(b.updatedAt) - Date.parse(a.updatedAt))
    .slice(0, MAX_SESSIONS)
}

function loadSessions(scope: string): ChatSession[] {
  return sanitizeSessions(readJson<unknown>(sessionStorageKey(scope), []))
}

function mergeRemoteSessions(
  local: ChatSession[],
  remote: ChatSession[],
): ChatSession[] {
  const remoteByConversation = new Map(
    remote
      .filter((session) => session.conversationId)
      .map((session) => [session.conversationId as string, session]),
  )
  const consumed = new Set<string>()
  const merged = local.map((session) => {
    const key = session.conversationId
    const server = key ? remoteByConversation.get(key) : undefined
    if (!server || !key) return session
    consumed.add(key)
    return {
      ...session,
      conversationId: key,
      title: server.title,
      messages: server.messages,
      updatedAt: server.updatedAt,
    }
  })

  for (const server of remote) {
    if (!server.conversationId || consumed.has(server.conversationId)) continue
    merged.push(server)
  }

  return merged
    .sort((a, b) => Date.parse(b.updatedAt) - Date.parse(a.updatedAt))
    .slice(0, MAX_SESSIONS)
}

function makeTitle(question: string): string {
  const clean = question.replace(/\s+/g, ' ').trim()
  return clean.length > 34 ? `${clean.slice(0, 34)}…` : clean
}

function sessionWithUpdatedMessages(
  session: ChatSession,
  messages: ChatMessage[],
): ChatSession {
  return {
    ...session,
    messages,
    updatedAt: new Date().toISOString(),
  }
}

export function useChatSessions(backend: WorkspaceBackend, scope = 'anonymous') {
  const [sessions, setSessions] = useState<ChatSession[]>(() => loadSessions(scope))
  const [activeId, setActiveId] = useState<string | null>(
    () => loadSessions(scope)[0]?.id ?? null,
  )
  const [isSending, setIsSending] = useState(false)
  const sendingRef = useRef(false)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    writeJson(sessionStorageKey(scope), sessions.slice(0, MAX_LOCAL_SESSIONS))
  }, [scope, sessions])

  useEffect(() => {
    let alive = true
    const loadRemote = async () => {
      const remote: ChatSession[] = []
      let offset = 0
      while (alive && remote.length < MAX_SESSIONS) {
        const batch = await backend.conversations.list(REMOTE_PAGE_SIZE, offset)
        remote.push(...batch)
        if (batch.length < REMOTE_PAGE_SIZE) break
        offset += REMOTE_PAGE_SIZE
      }
      if (!alive || remote.length === 0) return
      setSessions((prev) => mergeRemoteSessions(prev, remote))
      setActiveId((current) => current ?? remote[0]?.id ?? null)
    }

    void loadRemote().catch(() => {
      // 服务端历史不可用时继续使用本地缓存，不阻断当前问答。
    })
    return () => {
      alive = false
    }
  }, [backend, scope])

  const activeSession = useMemo(
    () => sessions.find((session) => session.id === activeId) ?? null,
    [activeId, sessions],
  )

  const activeMessages = activeSession?.messages ?? []

  const stop = useCallback(() => {
    abortRef.current?.abort()
  }, [])

  const selectSession = useCallback(
    (id: string) => {
      if (id === activeId) return
      abortRef.current?.abort()
      setActiveId(id)
    },
    [activeId],
  )

  const newChat = useCallback(() => {
    abortRef.current?.abort()
    setActiveId(null)
  }, [])

  const deleteSession = useCallback(
    (id: string) => {
      const target = sessions.find((session) => session.id === id)
      if (target?.conversationId) {
        void backend.conversations.remove(target.conversationId).catch(() => {
          // 服务端删除失败时保留本地删除结果，下次登录可重新同步。
        })
      }
      if (id === activeId) abortRef.current?.abort()
      setSessions((prev) => {
        const next = prev.filter((session) => session.id !== id)
        if (id === activeId) {
          setActiveId(next[0]?.id ?? null)
        }
        return next
      })
    },
    [activeId, backend, sessions],
  )

  const submit = useCallback(
    async (
      rawQuestion: string,
      options: { sessionId?: string; appendUser?: boolean } = {},
    ) => {
      const question = rawQuestion.trim()
      if (!question || sendingRef.current) return

      const targetId = options.sessionId ?? activeId
      const existing = targetId
        ? sessions.find((session) => session.id === targetId)
        : undefined
      const sessionId = existing?.id ?? createSessionId()
      const conversationId = existing?.conversationId ?? null
      const appendUser = options.appendUser ?? true

      const now = new Date().toISOString()
      const userMessage: ChatMessage = {
        id: createMessageId('user'),
        role: 'user',
        content: question,
        createdAt: now,
        status: 'done',
      }
      const assistantMessage: ChatMessage = {
        id: createMessageId('assistant'),
        role: 'assistant',
        content: '',
        createdAt: now,
        status: 'loading',
        retryQuestion: question,
      }

      if (existing) {
        setSessions((prev) =>
          prev.map((session) => {
            if (session.id !== sessionId) return session
            const messages = [
              ...session.messages,
              ...(appendUser ? [userMessage] : []),
              assistantMessage,
            ]
            const next = sessionWithUpdatedMessages(session, messages)
            return {
              ...next,
              title:
                session.messages.length === 0 ? makeTitle(question) : session.title,
            }
          }),
        )
        setActiveId(sessionId)
      } else {
        const session: ChatSession = {
          id: sessionId,
          conversationId: null,
          title: makeTitle(question),
          createdAt: now,
          updatedAt: now,
          messages: [...(appendUser ? [userMessage] : []), assistantMessage],
        }
        setSessions((prev) => [session, ...prev].slice(0, MAX_SESSIONS))
        setActiveId(sessionId)
      }

      sendingRef.current = true
      setIsSending(true)
      const controller = new AbortController()
      abortRef.current = controller

      try {
        let streamed = ''

        const patchAssistant = (patch: Partial<ChatMessage>) => {
          setSessions((prev) =>
            prev.map((session) => {
              if (session.id !== sessionId) return session
              const messages = session.messages.map((message) =>
                message.id === assistantMessage.id
                  ? { ...message, ...patch }
                  : message,
              )
              return sessionWithUpdatedMessages(session, messages)
            }),
          )
        }

        const result = await backend.chat.stream(
          {
            question,
            conversationId,
            signal: controller.signal,
          },
          {
            onStart: (nextConversationId) => {
              if (!nextConversationId) return
              setSessions((prev) =>
                prev.map((session) =>
                  session.id === sessionId
                    ? { ...session, conversationId: nextConversationId }
                    : session,
                ),
              )
            },
            onToken: (delta) => {
              streamed += delta
              patchAssistant({
                content: streamed,
                status: 'streaming',
                error: undefined,
              })
            },
            onAnswer: (content) => {
              streamed = content
              patchAssistant({
                content,
                status: 'streaming',
                error: undefined,
              })
            },
            onReset: () => {
              streamed = ''
              patchAssistant({
                content: '',
                status: 'loading',
                error: undefined,
              })
            },
            onSources: (sources, metadata) => {
              patchAssistant({ sources, metadata })
            },
          },
        )

        setSessions((prev) =>
          prev.map((session) => {
            if (session.id !== sessionId) return session
            const messages = session.messages.map((message) =>
              message.id === assistantMessage.id
                ? {
                    ...message,
                    content: result.answer || streamed,
                    sources: result.sources,
                    metadata: result.metadata,
                    status: 'done' as const,
                    error: undefined,
                  }
                : message,
            )
            return {
              ...sessionWithUpdatedMessages(session, messages),
              conversationId:
                result.metadata.conversation_id ?? session.conversationId,
            }
          }),
        )
      } catch (error) {
        const aborted = isApiError(error) && error.kind === 'aborted'
        const messageText = aborted
          ? '本次回答已取消，你可以重新提问。'
          : describeError(error)
        setSessions((prev) =>
          prev.map((session) => {
            if (session.id !== sessionId) return session
            const messages = session.messages.map((message) =>
              message.id === assistantMessage.id
                ? {
                    ...message,
                    status: 'error' as const,
                    error: messageText,
                    retryQuestion: question,
                  }
                : message,
            )
            return sessionWithUpdatedMessages(session, messages)
          }),
        )
      } finally {
        sendingRef.current = false
        setIsSending(false)
        abortRef.current = null
      }
    },
    [activeId, backend, sessions],
  )

  const send = useCallback(
    (question: string) => {
      void submit(question, { appendUser: true })
    },
    [submit],
  )

  const retry = useCallback(
    (sessionId: string, assistantMessageId: string) => {
      const session = sessions.find((item) => item.id === sessionId)
      const message = session?.messages.find((item) => item.id === assistantMessageId)
      if (!session || !message?.retryQuestion) return

      setSessions((prev) =>
        prev.map((item) =>
          item.id === sessionId
            ? {
                ...item,
                messages: item.messages.filter((entry) => entry.id !== assistantMessageId),
              }
            : item,
        ),
      )
      void submit(message.retryQuestion, { sessionId, appendUser: false })
    },
    [sessions, submit],
  )

  return {
    sessions,
    activeId,
    activeSession,
    activeMessages,
    isSending,
    send,
    retry,
    stop,
    newChat,
    selectSession,
    deleteSession,
  }
}

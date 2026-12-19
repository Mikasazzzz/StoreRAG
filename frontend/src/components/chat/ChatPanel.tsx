import { useEffect, useRef } from 'react'
import { AssistantMessage, UserMessage } from '@/components/chat/Message'
import { Composer } from '@/components/chat/Composer'
import { Welcome } from '@/components/chat/Welcome'
import { cn } from '@/lib/cn'
import type { DataMode } from '@/types/api'
import type { ChatMessage } from '@/types/workspace'

interface ChatPanelProps {
  sessionId: string | null
  messages: ChatMessage[]
  isSending: boolean
  mode: DataMode
  userName: string
  conversationId: string | null
  evidenceMessageId: string | null
  selectedSourceKey: string | null
  onSend: (question: string) => void
  onStop: () => void
  onRetry: (messageId: string) => void
  onCitationClick: (messageId: string, sourceIndex: number) => void
  onOpenEvidence: (messageId: string) => void
  onOpenKnowledge: () => void
}

export function ChatPanel({
  sessionId,
  messages,
  isSending,
  mode,
  userName,
  conversationId,
  evidenceMessageId,
  selectedSourceKey,
  onSend,
  onStop,
  onRetry,
  onCitationClick,
  onOpenEvidence,
  onOpenKnowledge,
}: ChatPanelProps) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const lastMessage = messages[messages.length - 1]
  const hasMessages = messages.length > 0

  useEffect(() => {
    const container = scrollRef.current
    if (!container) return
    const frame = window.requestAnimationFrame(() => {
      container.scrollTo({
        top: container.scrollHeight,
        behavior: sessionId ? 'smooth' : 'auto',
      })
    })
    return () => window.cancelAnimationFrame(frame)
  }, [sessionId, messages.length, lastMessage?.status, lastMessage?.content.length])

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div ref={scrollRef} className="scrollbar-thin min-h-0 flex-1 overflow-y-auto">
        <div
          className={cn(
            'mx-auto w-full max-w-[780px] px-3.5 sm:px-6',
            !hasMessages && 'flex min-h-full flex-col justify-center',
          )}
        >
          {!hasMessages ? (
            <Welcome userName={userName} mode={mode} onAsk={onSend} />
          ) : (
            <div className="space-y-7 py-5 sm:py-6" aria-live="polite">
              {messages.map((message) =>
                message.role === 'user' ? (
                  <UserMessage key={message.id} message={message} />
                ) : (
                  <AssistantMessage
                    key={message.id}
                    message={message}
                    activeSourceKey={
                      evidenceMessageId === message.id ? selectedSourceKey : null
                    }
                    onRetry={() => onRetry(message.id)}
                    onCitationClick={(sourceIndex) =>
                      onCitationClick(message.id, sourceIndex)
                    }
                    onOpenEvidence={() => onOpenEvidence(message.id)}
                    onOpenKnowledge={onOpenKnowledge}
                  />
                ),
              )}
              <div className="h-1" />
            </div>
          )}
        </div>
      </div>

      <Composer
        onSend={onSend}
        onStop={onStop}
        isSending={isSending}
        mode={mode}
        hasMessages={hasMessages}
        conversationId={conversationId}
      />
    </div>
  )
}

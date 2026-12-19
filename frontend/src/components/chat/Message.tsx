import {
  AlertCircle,
  Clock3,
  Layers3,
  PanelRightOpen,
  RefreshCw,
  ShieldCheck,
  ShieldQuestion,
} from 'lucide-react'
import { BrandMark } from '@/components/brand/Brand'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { CitationChip } from '@/components/chat/CitationChip'
import { MarkdownContent } from '@/components/chat/MarkdownContent'
import { formatClock, formatDuration } from '@/lib/format'
import { evidenceKey } from '@/hooks/useEvidence'
import { sourceTitle } from '@/lib/source'
import type { ChatMessage } from '@/types/workspace'

interface AssistantMessageProps {
  message: ChatMessage
  activeSourceKey?: string | null
  onRetry: () => void
  onCitationClick: (sourceIndex: number) => void
  onOpenEvidence: () => void
  onOpenKnowledge: () => void
}

function AssistantAvatar() {
  return (
    <div className="relative shrink-0">
      <BrandMark size={30} />
      <span className="absolute -bottom-0.5 -right-0.5 size-2.5 rounded-full border-2 border-cream bg-[#6fbf94]" />
    </div>
  )
}

export function AssistantLoadingMessage() {
  return (
    <div className="flex gap-3 animate-fade-in" aria-live="polite">
      <AssistantAvatar />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 text-[11.5px] text-ink-muted">
          <span className="font-medium text-ink-soft">门店知行</span>
          <span className="size-1 rounded-full bg-line-strong" />
          <span className="flex items-center gap-1.5 text-brand-600">
            <span className="relative flex size-1.5">
              <span className="absolute inline-flex size-full animate-ping rounded-full bg-brand-400 opacity-60" />
              <span className="relative inline-flex size-1.5 rounded-full bg-brand-500" />
            </span>
            正在检索运营知识库…
          </span>
        </div>
        <div className="mt-2.5 overflow-hidden rounded-2xl rounded-tl-md border border-line/90 bg-paper px-4 py-4 shadow-[0_1px_2px_rgb(16_42_36_/_0.03)]">
          <div className="space-y-2.5">
            <div className="h-3 w-[88%] animate-pulse rounded bg-[#e9ede6]" />
            <div className="h-3 w-[72%] animate-pulse rounded bg-[#edf0e9]" />
            <div className="h-3 w-[80%] animate-pulse rounded bg-[#eef1ea]" />
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-1.5 border-t border-line/70 pt-3">
            {['理解问题', '检索 SOP', '核对证据'].map((step, index) => (
              <span
                key={step}
                className="inline-flex items-center gap-1 rounded-full bg-[#f3f6f1] px-2 py-0.5 text-[10px] text-ink-muted"
                style={{ animationDelay: `${index * 180}ms` }}
              >
                <span className="size-1 rounded-full bg-brand-400/70 animate-breathe" />
                {step}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

function AssistantErrorMessage({
  message,
  onRetry,
}: {
  message: ChatMessage
  onRetry: () => void
}) {
  return (
    <div className="flex gap-3 animate-fade-in">
      <AssistantAvatar />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 text-[11.5px] text-ink-muted">
          <span className="font-medium text-ink-soft">门店知行</span>
          <span className="size-1 rounded-full bg-line-strong" />
          <span>{formatClock(message.createdAt)}</span>
        </div>
        <div className="mt-2.5 rounded-2xl rounded-tl-md border border-[#f0d6d0] bg-[#fdf6f3] p-4">
          <div className="flex items-start gap-2.5">
            <AlertCircle className="mt-0.5 size-4 shrink-0 text-[#b4453a]" />
            <div className="min-w-0">
              <p className="text-[13px] font-medium text-[#8e352b]">这次回答没有完成</p>
              <p className="mt-1 text-[12px] leading-relaxed text-[#8a5a52]">
                {message.error ?? '请求失败，请稍后重试。'}
              </p>
            </div>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              className="border-[#e8cdc7] bg-white/70 text-[#8e352b] hover:border-[#d9b0a7] hover:bg-white"
              leftIcon={<RefreshCw className="size-3.5" />}
              onClick={onRetry}
            >
              重新提问
            </Button>
            <span className="text-[10.5px] text-[#a9827a]">
              复用当前会话上下文，不会重复产生确认操作
            </span>
          </div>
        </div>
      </div>
    </div>
  )
}

export function AssistantMessage({
  message,
  activeSourceKey,
  onRetry,
  onCitationClick,
  onOpenEvidence,
  onOpenKnowledge,
}: AssistantMessageProps) {
  if (
    message.status === 'loading' ||
    (message.status === 'streaming' && !message.content.trim())
  ) {
    return <AssistantLoadingMessage />
  }
  if (message.status === 'error') {
    return <AssistantErrorMessage message={message} onRetry={onRetry} />
  }

  const sources = message.sources ?? []
  const metadata = message.metadata
  const retrievalSkipped = metadata?.retrieval?.retrieval_skipped === true
  const isStreaming = message.status === 'streaming'

  return (
    <div className="flex gap-3 animate-fade-up">
      <AssistantAvatar />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px]">
          <span className="font-medium text-ink-soft">门店知行</span>
          <span className="size-1 rounded-full bg-line-strong" />
          <span className="text-ink-muted">{formatClock(message.createdAt)}</span>
          {isStreaming && (
            <Badge tone="brand" className="ml-0.5">
              正在生成
            </Badge>
          )}
          {metadata?.is_grounded === false && (
            <Badge tone="amber" className="ml-0.5">
              未完全基于资料
            </Badge>
          )}
        </div>

        <div className="mt-2 rounded-2xl rounded-tl-md border border-line/80 bg-paper px-4 py-3.5 shadow-[0_1px_2px_rgb(16_42_36_/_0.025)] sm:px-5 sm:py-4">
          <MarkdownContent
            content={message.content}
            sourceCount={sources.length}
            onCitationClick={onCitationClick}
          />
          {isStreaming && (
            <span className="ml-0.5 inline-block h-3.5 w-[3px] animate-pulse rounded-full bg-brand-500 align-middle" />
          )}

          {!isStreaming && sources.length > 0 ? (
            <div className="mt-4 border-t border-dashed border-line pt-3">
              <div className="mb-2 flex items-center gap-1.5">
                <Layers3 className="size-3.5 text-apricot-deep" strokeWidth={1.8} />
                <span className="text-[10.5px] font-semibold tracking-wide text-ink-soft">
                  引用来源
                </span>
                <span className="rounded-full bg-[#f2f5ef] px-1.5 text-[9.5px] text-ink-muted">
                  {sources.length}
                </span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {sources.map((source, index) => {
                  const key = evidenceKey(source, index)
                  return (
                    <CitationChip
                      key={key}
                      index={index}
                      title={sourceTitle(source)}
                      active={activeSourceKey === key}
                      onClick={() => onCitationClick(index)}
                    />
                  )
                })}
              </div>
            </div>
          ) : !isStreaming ? (
            <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-dashed border-line bg-[#fafbf8] px-3 py-2.5">
              <p className="flex items-center gap-1.5 text-[11px] text-ink-muted">
                <ShieldQuestion className="size-3.5" />
                {retrievalSkipped
                  ? '本轮为日常对话，未使用知识库资料'
                  : '本次回答没有可引用的知识库资料'}
              </p>
              <button
                type="button"
                onClick={onOpenKnowledge}
                className="text-[11px] font-medium text-brand-600 hover:underline"
              >
                查看知识库
              </button>
            </div>
          ) : null}

          {isStreaming && (
            <div className="mt-3 flex items-center gap-1.5 text-[10px] text-ink-muted">
              <span className="size-1.5 animate-pulse rounded-full bg-brand-400" />
              正在核对引用并继续生成…
            </div>
          )}

          {!isStreaming && (
            <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[10px] text-ink-muted">
              {metadata && (
                <>
                  <span className="inline-flex items-center gap-1">
                    <Layers3 className="size-3" />
                    {retrievalSkipped
                      ? '未检索知识库'
                      : `检索 ${metadata.retrieval?.top_k ?? sources.length} 段`}
                    {' · '}引用 {sources.length} 段
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <Clock3 className="size-3" />
                    {formatDuration(metadata.duration_ms)}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <ShieldCheck className="size-3 text-brand-500" />
                    {metadata.is_grounded === false
                      ? '证据待核对'
                      : retrievalSkipped
                        ? '日常对话'
                        : sources.length === 0
                          ? '未找到可用资料'
                          : '基于知识库生成'}
                  </span>
                </>
              )}
              <button
                type="button"
                onClick={onOpenEvidence}
                className="ml-auto inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[10px] font-medium text-brand-600 transition-colors hover:bg-brand-50"
              >
                <PanelRightOpen className="size-3" />
                查看依据
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export function UserMessage({ message }: { message: ChatMessage }) {
  return (
    <div className="flex flex-col items-end gap-1 animate-fade-up">
      <div className="max-w-[88%] rounded-2xl rounded-br-md bg-brand-600 px-4 py-3 text-[13.5px] leading-relaxed text-[#faf8f0] shadow-[0_1px_2px_rgb(18_86_76_/_0.18)] sm:max-w-[78%]">
        <p className="whitespace-pre-wrap break-words">{message.content}</p>
      </div>
      <span className="pr-1 text-[9.5px] text-ink-muted">{formatClock(message.createdAt)}</span>
    </div>
  )
}

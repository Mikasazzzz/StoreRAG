import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { ArrowUp, Command, Square } from 'lucide-react'
import { cn } from '@/lib/cn'
import { shortId } from '@/lib/format'
import type { DataMode } from '@/types/api'

interface ComposerProps {
  onSend: (question: string) => void
  onStop: () => void
  isSending: boolean
  mode: DataMode
  hasMessages: boolean
  conversationId: string | null
}

const MAX_LENGTH = 2000

export function Composer({
  onSend,
  onStop,
  isSending,
  mode,
  hasMessages,
  conversationId,
}: ComposerProps) {
  const [value, setValue] = useState('')
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    const textarea = textareaRef.current
    if (!textarea) return
    textarea.style.height = 'auto'
    textarea.style.height = `${Math.min(textarea.scrollHeight, 152)}px`
  }, [value])

  const trimmed = value.trim()
  const canSend = trimmed.length > 0 && !isSending

  const submit = () => {
    if (!canSend) return
    onSend(trimmed)
    setValue('')
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      submit()
    }
  }

  return (
    <div className="shrink-0 border-t border-line/70 bg-cream px-3 pb-2 pt-3 sm:px-6 sm:pb-3">
      <div className="mx-auto w-full max-w-[760px]">
        <div
          className={cn(
            'rounded-[20px] border bg-paper p-1.5 transition-all duration-200',
            'border-line-strong/80 shadow-[0_8px_30px_-20px_rgb(16_42_36_/_0.3)]',
            'focus-within:border-brand-300 focus-within:shadow-[0_10px_36px_-20px_rgb(23_105_93_/_0.35)]',
          )}
        >
          <div className="flex items-end gap-1.5">
            <div className="mb-1.5 ml-1 hidden size-7 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-500 sm:flex">
              <Command className="size-3.5" strokeWidth={1.8} aria-hidden />
            </div>
            <label htmlFor="composer-input" className="sr-only">
              输入门店运营问题
            </label>
            <textarea
              id="composer-input"
              ref={textareaRef}
              value={value}
              onChange={(event) => setValue(event.target.value.slice(0, MAX_LENGTH))}
              onKeyDown={handleKeyDown}
              rows={1}
              maxLength={MAX_LENGTH}
              placeholder={
                hasMessages
                  ? '继续追问，或换一种说法…'
                  : '输入门店运营问题，例如：顾客没有小票可以退款吗？'
              }
              className="max-h-[152px] min-h-[42px] flex-1 resize-none bg-transparent px-1 py-2.5 text-[13.5px] leading-relaxed text-ink outline-none placeholder:text-[#96a29d]"
            />
            <button
              type="button"
              onClick={isSending ? onStop : submit}
              disabled={!isSending && !canSend}
              aria-label={isSending ? '停止等待回答' : '发送问题'}
              title={isSending ? '停止等待' : '发送（Enter）'}
              className={cn(
                'mb-0.5 flex size-9 shrink-0 items-center justify-center rounded-xl transition-all duration-150',
                isSending
                  ? 'bg-brand-50 text-brand-700 hover:bg-brand-100'
                  : canSend
                    ? 'bg-brand-600 text-white shadow-[0_2px_6px_rgb(23_105_93_/_0.25)] hover:bg-brand-700 active:scale-95'
                    : 'bg-[#eef1ea] text-[#aeb8b2]',
              )}
            >
              {isSending ? (
                <Square className="size-3 fill-current" strokeWidth={0} />
              ) : (
                <ArrowUp className="size-4" strokeWidth={2.1} />
              )}
            </button>
          </div>
        </div>

        <div className="mt-1.5 flex items-center justify-between gap-3 px-1 text-[9.5px] text-ink-muted sm:text-[10px]">
          <span className="flex items-center gap-1.5">
            <span className="hidden items-center gap-1 sm:flex">
              <kbd className="rounded border border-line bg-paper px-1 py-[1px] font-sans text-[9px] text-ink-soft">
                Enter
              </kbd>
              发送
            </span>
            <span className="hidden text-line-strong sm:inline">·</span>
            <span className="hidden sm:inline">
              <kbd className="rounded border border-line bg-paper px-1 py-[1px] font-sans text-[9px] text-ink-soft">
                Shift + Enter
              </kbd>{' '}
              换行
            </span>
            {isSending && (
              <span className="flex items-center gap-1 text-brand-600">
                <span className="size-1 animate-breathe rounded-full bg-brand-500" />
                正在生成回答，可停止等待
              </span>
            )}
          </span>
          <span className="min-w-0 truncate">
            {trimmed.length > 1800 && (
              <span className="mr-2 tabular-nums text-apricot-deep">
                {trimmed.length}/{MAX_LENGTH}
              </span>
            )}
            {mode === 'mock'
              ? '演示模式 · 内置示例回答，不调用大模型'
              : conversationId
                ? `会话 ${shortId(conversationId)} · AI 生成内容仅供参考`
                : '真实 API · AI 生成内容仅供参考'}
          </span>
        </div>
      </div>
    </div>
  )
}

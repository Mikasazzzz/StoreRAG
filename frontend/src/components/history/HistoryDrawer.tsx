import { MessageSquareText, Plus, Trash2 } from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { Drawer } from '@/components/common/Drawer'
import { EmptyState } from '@/components/common/EmptyState'
import { cn } from '@/lib/cn'
import { formatRelativeTime, shortId } from '@/lib/format'
import type { ChatSession } from '@/types/workspace'

interface HistoryDrawerProps {
  open: boolean
  onClose: () => void
  sessions: ChatSession[]
  activeId: string | null
  onSelect: (id: string) => void
  onDelete: (id: string) => void
  onNew: () => void
}

function preview(session: ChatSession): string {
  const lastAssistant = [...session.messages]
    .reverse()
    .find((message) => message.role === 'assistant' && message.status === 'done')
  return (
    lastAssistant?.content.replace(/[#>*`\n]/g, ' ').slice(0, 64) ||
    '还没有回答内容'
  )
}

export function HistoryDrawer({
  open,
  onClose,
  sessions,
  activeId,
  onSelect,
  onDelete,
  onNew,
}: HistoryDrawerProps) {
  return (
    <Drawer
      open={open}
      onClose={onClose}
      side="left"
      width="sm"
      title="历史会话"
      subtitle="登录后可恢复当前账号的云端会话"
      icon={<MessageSquareText className="size-4" />}
      actions={
        <Button
          size="sm"
          variant="secondary"
          leftIcon={<Plus className="size-3.5" />}
          onClick={() => {
            onNew()
            onClose()
          }}
        >
          新会话
        </Button>
      }
      footer={
        <p className="text-[10px] leading-relaxed text-ink-muted">
          聊天记录保存在后端，按账号隔离；重新登录或换设备后会自动恢复。浏览器缓存仅用于
          加快首次打开。
        </p>
      }
      bodyClassName="px-2.5 py-3"
    >
      {sessions.length === 0 ? (
        <EmptyState
          icon={MessageSquareText}
          title="还没有历史会话"
          description="发出第一个问题后，会话会自动保存到当前账号，之后可继续追问。"
          action={
            <Button size="sm" variant="secondary" onClick={onNew}>
              开始新会话
            </Button>
          }
        />
      ) : (
        <div className="space-y-1.5">
          {sessions.map((session) => {
            const active = session.id === activeId
            const lastAt = session.messages[session.messages.length - 1]?.createdAt
            return (
              <div
                key={session.id}
                className={cn(
                  'group relative rounded-xl border transition-colors',
                  active
                    ? 'border-brand-200 bg-brand-50/60'
                    : 'border-transparent hover:border-line hover:bg-paper',
                )}
              >
                <button
                  type="button"
                  onClick={() => {
                    onSelect(session.id)
                    onClose()
                  }}
                  className="w-full px-3 py-2.5 pr-9 text-left"
                >
                  <div className="flex items-start gap-2">
                    <span
                      className={cn(
                        'mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-md',
                        active
                          ? 'bg-brand-600 text-white'
                          : 'bg-[#eef2ec] text-brand-500',
                      )}
                    >
                      <MessageSquareText className="size-3" strokeWidth={1.8} />
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <h3 className="truncate text-[12px] font-medium text-ink">
                          {session.title}
                        </h3>
                        {active && (
                          <Badge tone="green" className="shrink-0 px-1.5 py-0 text-[8.5px]">
                            当前
                          </Badge>
                        )}
                      </div>
                      <p className="mt-0.5 line-clamp-1 text-[10px] leading-relaxed text-ink-muted">
                        {preview(session)}
                      </p>
                      <div className="mt-1 flex items-center gap-1.5 text-[9px] text-ink-muted">
                        <span>{formatRelativeTime(lastAt ?? session.updatedAt)}</span>
                        <span className="size-0.5 rounded-full bg-line-strong" />
                        <span>{session.messages.length} 条消息</span>
                        {session.conversationId && (
                          <>
                            <span className="size-0.5 rounded-full bg-line-strong" />
                            <span className="font-mono">
                              {shortId(session.conversationId, 6)}
                            </span>
                          </>
                        )}
                      </div>
                    </div>
                  </div>
                </button>
                <button
                  type="button"
                  onClick={(event) => {
                    event.stopPropagation()
                    onDelete(session.id)
                  }}
                  aria-label={`删除会话「${session.title}」`}
                  title="删除本地会话记录"
                  className="absolute right-1.5 top-2 flex size-7 items-center justify-center rounded-md text-ink-muted opacity-0 transition-all hover:bg-[#fbebe8] hover:text-[#a33f34] group-hover:opacity-100 focus-visible:opacity-100"
                >
                  <Trash2 className="size-3.5" />
                </button>
              </div>
            )
          })}
        </div>
      )}
    </Drawer>
  )
}

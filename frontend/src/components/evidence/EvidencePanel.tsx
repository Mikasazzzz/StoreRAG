import { useEffect, useRef, useState } from 'react'
import {
  BookMarked,
  BookOpenCheck,
  FileText,
  Info,
  Layers3,
  ShieldCheck,
  X,
} from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { EmptyState } from '@/components/common/EmptyState'
import { Modal } from '@/components/common/Modal'
import { Skeleton } from '@/components/common/Skeleton'
import { cn } from '@/lib/cn'
import { formatDateTime } from '@/lib/format'
import type { EvidenceItem } from '@/hooks/useEvidence'

interface EvidencePanelProps {
  items: EvidenceItem[]
  isLoading: boolean
  selectedKey: string | null
  onSelect: (key: string) => void
  onOpenKnowledge: (documentId?: string) => void
  onClose?: () => void
  hideHeader?: boolean
}

function Score({ label, value }: { label: string; value: number }) {
  return (
    <span className="inline-flex items-center gap-1 rounded bg-[#f4f6f1] px-1.5 py-0.5 font-mono text-[9px] text-ink-muted">
      {label}
      <span className="text-ink-soft">{value.toFixed(3)}</span>
    </span>
  )
}

function EvidenceCard({
  item,
  active,
  onSelect,
  onDetail,
  cardRef,
}: {
  item: EvidenceItem
  active: boolean
  onSelect: () => void
  onDetail: () => void
  cardRef?: (node: HTMLDivElement | null) => void
}) {
  return (
    <div
      ref={cardRef}
      className={cn(
        'group overflow-hidden rounded-xl border bg-paper transition-all duration-200',
        active
          ? 'border-apricot/70 shadow-[0_4px_18px_-12px_rgb(196_122_50_/_0.5)] ring-2 ring-apricot/15'
          : 'border-line/90 hover:border-brand-200 hover:shadow-[0_4px_16px_-14px_rgb(16_42_36_/_0.35)]',
      )}
    >
      <button type="button" onClick={onSelect} className="w-full px-3 pb-2.5 pt-3 text-left">
        <div className="flex items-start gap-2">
          <span
            className={cn(
              'flex size-6 shrink-0 items-center justify-center rounded-md text-[10px] font-semibold tabular-nums',
              active ? 'bg-apricot text-white' : 'bg-[#eef2ec] text-brand-600',
            )}
          >
            {String(item.index + 1).padStart(2, '0')}
          </span>
          <div className="min-w-0 flex-1">
            <h3 className="line-clamp-2 text-[12px] font-semibold leading-snug text-ink">
              {item.title}
            </h3>
            <div className="mt-1 flex flex-wrap items-center gap-1.5">
              {item.version && (
                <Badge tone="brand" className="px-1.5 py-0 text-[9px]">
                  {item.version}
                </Badge>
              )}
              <span className="inline-flex items-center gap-1 text-[9.5px] text-ink-muted">
                <FileText className="size-2.5" />
                <span className="max-w-[150px] truncate">{item.sourcePath}</span>
              </span>
              {item.pageNumber != null && (
                <span className="text-[9.5px] text-ink-muted">第 {item.pageNumber} 页</span>
              )}
            </div>
          </div>
        </div>

        <div className="relative mt-2.5">
          {item.loading ? (
            <div className="space-y-1.5 rounded-lg border-l-2 border-line bg-[#fafbf8] py-2 pl-2.5 pr-2">
              <Skeleton className="h-2.5 w-[92%]" />
              <Skeleton className="h-2.5 w-[78%]" />
              <Skeleton className="h-2.5 w-[86%]" />
            </div>
          ) : item.error && !item.snippet ? (
            <p className="rounded-lg border border-[#f0dfc5] bg-[#fdf8ee] px-2.5 py-2 text-[10px] leading-relaxed text-[#8f6a33]">
              {item.error}
            </p>
          ) : (
            <p className="line-clamp-4 whitespace-pre-wrap rounded-lg border-l-2 border-apricot/55 bg-[#fdfaf4] py-1.5 pl-2.5 pr-2 text-[10.5px] leading-[1.65] text-[#4f5a56]">
              {item.snippet}
            </p>
          )}
        </div>
      </button>

      <div className="flex items-center justify-between gap-2 border-t border-line/60 bg-[#fbfcf9] px-3 py-1.5">
        <div className="flex min-w-0 items-center gap-1">
          <Layers3 className="size-2.5 shrink-0 text-ink-muted" />
          <span className="truncate font-mono text-[8.5px] text-ink-muted">
            {item.chunkId ? item.chunkId.slice(-10) : 'chunk 未知'}
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {item.scores.dense != null && <Score label="D" value={item.scores.dense} />}
          {item.scores.rerank != null && <Score label="R" value={item.scores.rerank} />}
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation()
              onDetail()
            }}
            className="rounded-md px-1.5 py-0.5 text-[9.5px] font-medium text-brand-600 transition-colors hover:bg-brand-50"
          >
            查看详情
          </button>
        </div>
      </div>
    </div>
  )
}

export function EvidencePanel({
  items,
  isLoading,
  selectedKey,
  onSelect,
  onOpenKnowledge,
  onClose,
  hideHeader = false,
}: EvidencePanelProps) {
  const [detailKey, setDetailKey] = useState<string | null>(null)
  const activeCardRef = useRef<HTMLDivElement | null>(null)
  const detailItem = items.find((item) => item.key === detailKey) ?? null

  useEffect(() => {
    if (!selectedKey) return
    const timer = window.setTimeout(() => {
      activeCardRef.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    }, 80)
    return () => window.clearTimeout(timer)
  }, [selectedKey, items.length])

  useEffect(() => {
    if (detailKey && !items.some((item) => item.key === detailKey)) {
      setDetailKey(null)
    }
  }, [detailKey, items])

  return (
    <div className="flex h-full min-h-0 flex-col bg-[#f3f5f0]">
      {!hideHeader && (
        <header className="shrink-0 border-b border-line/80 bg-[#f6f7f3]/90 px-4 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex size-8 items-center justify-center rounded-lg border border-line bg-paper text-brand-600 shadow-[0_1px_2px_rgb(16_42_36_/_0.03)]">
              <BookMarked className="size-4" strokeWidth={1.75} />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5">
                <h2 className="text-[12.5px] font-semibold text-ink">证据来源</h2>
                <span className="rounded-full bg-brand-50 px-1.5 py-0.5 text-[9.5px] font-medium tabular-nums text-brand-600">
                  {items.length}
                </span>
              </div>
              <p className="mt-0.5 text-[9.5px] text-ink-muted">
                当前回答引用的知识库资料
              </p>
            </div>
            {onClose && (
              <button
                type="button"
                onClick={onClose}
                aria-label="关闭证据面板"
                className="flex size-7 items-center justify-center rounded-lg text-ink-muted hover:bg-ink/5 hover:text-ink"
              >
                <X className="size-3.5" />
              </button>
            )}
          </div>
        </header>
      )}

      <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-3 py-3">
        {items.length === 0 ? (
          isLoading ? (
            <div className="space-y-2.5">
              {[0, 1, 2].map((index) => (
                <div key={index} className="rounded-xl border border-line bg-paper p-3">
                  <div className="flex items-center gap-2">
                    <Skeleton className="size-6 rounded-md" />
                    <Skeleton className="h-3 w-2/3" />
                  </div>
                  <Skeleton className="mt-2.5 h-12 w-full rounded-lg" />
                </div>
              ))}
            </div>
          ) : (
            <EmptyState
              compact
              icon={BookOpenCheck}
              title="还没有可展示的依据"
              description="当回答引用知识库资料时，这里会展示文档、相关片段与来源。"
              className="pt-10"
            />
          )
        ) : (
          <div className="space-y-2.5">
            {items.map((item) => (
              <EvidenceCard
                key={item.key}
                item={item}
                active={selectedKey === item.key}
                onSelect={() => onSelect(item.key)}
                onDetail={() => {
                  onSelect(item.key)
                  setDetailKey(item.key)
                }}
                cardRef={selectedKey === item.key ? (node) => (activeCardRef.current = node) : undefined}
              />
            ))}
          </div>
        )}
      </div>

      <footer className="shrink-0 border-t border-line/70 px-3.5 py-2.5">
        <p className="flex items-start gap-1.5 text-[9px] leading-relaxed text-ink-muted">
          <ShieldCheck className="mt-[1px] size-3 shrink-0 text-brand-500" />
          引用来自本次检索结果，未做改写。片段用于核对，最终以文档原文与最新制度为准。
        </p>
      </footer>

      <Modal
        open={Boolean(detailItem)}
        onClose={() => setDetailKey(null)}
        title={detailItem?.title ?? '证据详情'}
        eyebrow="知识库证据"
        description={
          detailItem
            ? `${detailItem.sourcePath}${detailItem.pageNumber ? ` · 第 ${detailItem.pageNumber} 页` : ''}`
            : undefined
        }
        icon={<Info className="size-5" />}
        size="lg"
        footer={
          <>
            <Button variant="ghost" onClick={() => setDetailKey(null)}>
              关闭
            </Button>
            <Button
              variant="secondary"
              onClick={() => {
                onOpenKnowledge(detailItem?.documentId ?? undefined)
                setDetailKey(null)
              }}
            >
              在知识库中查看
            </Button>
          </>
        }
      >
        {detailItem ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="brand">
                来源 {String(detailItem.index + 1).padStart(2, '0')}
              </Badge>
              {detailItem.version ? (
                <Badge tone="apricot">文件版本 {detailItem.version}</Badge>
              ) : (
                <Badge tone="gray">版本信息未提供</Badge>
              )}
              {detailItem.document?.status && (
                <Badge tone={detailItem.document.status === 'indexed' ? 'green' : 'amber'}>
                  {detailItem.document.status === 'indexed' ? '已入库' : detailItem.document.status}
                </Badge>
              )}
            </div>

            <div className="rounded-xl border border-[#f0e0c9] bg-[#fdfaf4] p-4">
              <p className="whitespace-pre-wrap text-[13px] leading-[1.85] text-[#3f4b47]">
                {detailItem.fullContent || (detailItem.error ?? '暂无片段内容')}
              </p>
            </div>

            <dl className="grid grid-cols-1 gap-2 rounded-xl border border-line bg-[#fbfcf9] p-3 text-[11px] sm:grid-cols-2">
              <div>
                <dt className="text-[9.5px] text-ink-muted">文档 ID</dt>
                <dd className="mt-0.5 break-all font-mono text-[10px] text-ink-soft">
                  {detailItem.documentId ?? '—'}
                </dd>
              </div>
              <div>
                <dt className="text-[9.5px] text-ink-muted">Chunk ID</dt>
                <dd className="mt-0.5 break-all font-mono text-[10px] text-ink-soft">
                  {detailItem.chunkId ?? '—'}
                </dd>
              </div>
              <div>
                <dt className="text-[9.5px] text-ink-muted">文档更新时间</dt>
                <dd className="mt-0.5 text-ink-soft">
                  {detailItem.document?.updated_at
                    ? formatDateTime(detailItem.document.updated_at)
                    : '—'}
                </dd>
              </div>
              <div>
                <dt className="text-[9.5px] text-ink-muted">检索分数</dt>
                <dd className="mt-1 flex flex-wrap gap-1">
                  {detailItem.scores.dense != null && (
                    <Score label="Dense" value={detailItem.scores.dense} />
                  )}
                  {detailItem.scores.bm25 != null && (
                    <Score label="BM25" value={detailItem.scores.bm25} />
                  )}
                  {detailItem.scores.rrf != null && (
                    <Score label="RRF" value={detailItem.scores.rrf} />
                  )}
                  {detailItem.scores.rerank != null && (
                    <Score label="Rerank" value={detailItem.scores.rerank} />
                  )}
                  {detailItem.scores.dense == null &&
                    detailItem.scores.bm25 == null &&
                    detailItem.scores.rrf == null &&
                    detailItem.scores.rerank == null && (
                      <span className="text-[10px] text-ink-muted">未提供</span>
                    )}
                </dd>
              </div>
            </dl>

            {detailItem.error && (
              <p className="rounded-lg border border-[#f0dfc5] bg-[#fdf8ee] px-3 py-2 text-[11px] text-[#8f6a33]">
                {detailItem.error}
              </p>
            )}
          </div>
        ) : null}
      </Modal>
    </div>
  )
}

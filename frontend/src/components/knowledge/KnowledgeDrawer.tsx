import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  ArrowLeft,
  BookOpenText,
  Clock3,
  FileText,
  HardDrive,
  Hash,
  Inbox,
  Layers3,
  LockKeyhole,
  RefreshCw,
  Search,
  Share2,
  ShieldAlert,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { Drawer } from '@/components/common/Drawer'
import { EmptyState } from '@/components/common/EmptyState'
import { Skeleton } from '@/components/common/Skeleton'
import { DocumentShareDialog } from '@/components/knowledge/DocumentShareDialog'
import { UploadDialog } from '@/components/knowledge/UploadDialog'
import { canRequestDelete, canShare } from '@/config/roles'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { describeError } from '@/lib/http'
import { cn } from '@/lib/cn'
import {
  documentStatusMeta,
  documentTitle,
  formatDateTime,
  formatFileSize,
  formatRelativeTime,
} from '@/lib/format'
import type {
  AppUser,
  DocumentChunk,
  DocumentItem,
  UploadResult,
} from '@/types/api'
import type { WorkspaceBackend } from '@/types/workspace'

interface KnowledgeDrawerProps {
  open: boolean
  onClose: () => void
  backend: WorkspaceBackend
  user: AppUser
  initialDocumentId?: string | null
  refreshKey?: number
  onRequestDelete: (document: DocumentItem) => void
}

type FilterId = 'all' | 'indexed' | 'processing' | 'failed'

const FILTERS: Array<{ id: FilterId; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'indexed', label: '已入库' },
  { id: 'processing', label: '处理中' },
  { id: 'failed', label: '异常' },
]

function isProcessing(status: string): boolean {
  return status === 'pending' || status === 'processing' || status === 'deleting'
}

function matchesFilter(document: DocumentItem, filter: FilterId): boolean {
  if (filter === 'all') return true
  if (filter === 'indexed') return document.status === 'indexed'
  if (filter === 'failed') return document.status === 'failed'
  return isProcessing(document.status)
}

function MetaItem({
  icon: Icon,
  label,
  value,
}: {
  icon: typeof FileText
  label: string
  value: string
}) {
  return (
    <div className="rounded-xl border border-line bg-[#fbfcf9] px-3 py-2.5">
      <div className="flex items-center gap-1.5 text-[9.5px] text-ink-muted">
        <Icon className="size-3" strokeWidth={1.8} />
        {label}
      </div>
      <p className="mt-1 truncate text-[12px] font-medium text-ink" title={value}>
        {value}
      </p>
    </div>
  )
}

export function KnowledgeDrawer({
  open,
  onClose,
  backend,
  user,
  initialDocumentId,
  refreshKey = 0,
  onRequestDelete,
}: KnowledgeDrawerProps) {
  const isDesktop = useMediaQuery('(min-width: 768px)')
  const [documents, setDocuments] = useState<DocumentItem[]>([])
  const [loading, setLoading] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<FilterId>('all')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [chunks, setChunks] = useState<DocumentChunk[]>([])
  const [chunksLoading, setChunksLoading] = useState(false)
  const [chunksError, setChunksError] = useState<string | null>(null)
  const [showAllChunks, setShowAllChunks] = useState(false)
  const [uploadOpen, setUploadOpen] = useState(false)
  const [shareDocument, setShareDocument] = useState<DocumentItem | null>(null)

  const canManage = canRequestDelete(user.role)
  const canManageShare = canShare(user.role)

  const load = useCallback(
    async (kind: 'initial' | 'refresh' | 'silent' = 'initial') => {
      if (kind === 'initial') setLoading(true)
      if (kind === 'refresh') setRefreshing(true)
      try {
        const items = await backend.documents.list(100)
        setDocuments(items)
        setError(null)
      } catch (loadError) {
        setError(describeError(loadError))
      } finally {
        if (kind === 'initial') setLoading(false)
        if (kind === 'refresh') setRefreshing(false)
      }
    },
    [backend],
  )

  useEffect(() => {
    if (!open) return
    void load('initial')
  }, [open, refreshKey, load])

  useEffect(() => {
    if (!open || !initialDocumentId) return
    setSelectedId(initialDocumentId)
  }, [open, initialDocumentId])

  useEffect(() => {
    if (!isDesktop || !open || selectedId) return
    if (documents.length > 0) {
      const preferred =
        documents.find((document) => document.status === 'indexed') ?? documents[0]
      setSelectedId(preferred.document_id)
    }
  }, [documents, isDesktop, open, selectedId])

  useEffect(() => {
    if (!open) return
    if (!documents.some((document) => isProcessing(document.status))) return
    const timer = window.setInterval(() => {
      void load('silent')
    }, 6_000)
    return () => window.clearInterval(timer)
  }, [documents, load, open])

  const selectedDocument =
    documents.find((document) => document.document_id === selectedId) ?? null

  useEffect(() => {
    setShowAllChunks(false)
    setChunks([])
    setChunksError(null)

    if (!open || !selectedDocument) return
    if (selectedDocument.status !== 'indexed' && selectedDocument.status !== 'deleting') {
      return
    }

    let alive = true
    setChunksLoading(true)

    backend.documents
      .chunks(selectedDocument.document_id)
      .then((response) => {
        if (alive) setChunks(response.chunks)
      })
      .catch((chunkError: unknown) => {
        if (alive) setChunksError(describeError(chunkError))
      })
      .finally(() => {
        if (alive) setChunksLoading(false)
      })

    return () => {
      alive = false
    }
  }, [backend, open, refreshKey, selectedDocument?.document_id, selectedDocument?.status])

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return documents.filter((document) => {
      if (!matchesFilter(document, filter)) return false
      if (!needle) return true
      return (
        document.filename.toLowerCase().includes(needle) ||
        (document.file_path?.toLowerCase().includes(needle) ?? false) ||
        document.document_id.toLowerCase().includes(needle)
      )
    })
  }, [documents, filter, query])

  const counts = useMemo(
    () => ({
      all: documents.length,
      indexed: documents.filter((document) => document.status === 'indexed').length,
      processing: documents.filter((document) => isProcessing(document.status)).length,
      failed: documents.filter((document) => document.status === 'failed').length,
    }),
    [documents],
  )

  const handleUploaded = (result: UploadResult) => {
    setSelectedId(result.document_id)
    void load('silent')
  }

  const statusMeta = selectedDocument
    ? documentStatusMeta(selectedDocument.status)
    : null
  const canDeleteSelected =
    selectedDocument != null &&
    (selectedDocument.can_delete ?? canManage) &&
    (selectedDocument.status === 'indexed' || selectedDocument.status === 'deleting')
  const canShareSelected =
    selectedDocument != null &&
    (selectedDocument.can_share ?? canManageShare) &&
    selectedDocument.status !== 'deleted'

  return (
    <>
      <Drawer
        open={open}
        onClose={onClose}
        width="xl"
        title="运营知识库"
        subtitle={
          documents.length > 0
            ? `${counts.indexed} 份已入库 · 共 ${counts.all} 份文档`
            : '总部 SOP 与运营制度'
        }
        icon={<BookOpenText className="size-4" />}
        actions={
          <>
            <Button
              size="icon-sm"
              variant="outline"
              aria-label="刷新文档列表"
              title="刷新"
              onClick={() => void load('refresh')}
              disabled={refreshing}
            >
              <RefreshCw className={cn('size-3.5', refreshing && 'animate-spin')} />
            </Button>
            {canManage && (
              <Button
                size="sm"
                leftIcon={<Upload className="size-3.5" />}
                onClick={() => setUploadOpen(true)}
              >
                上传
              </Button>
            )}
          </>
        }
        footer={
          <div className="flex items-center justify-between gap-3 text-[10px] text-ink-muted">
            <span className="flex items-center gap-1.5">
              <LockKeyhole className="size-3" />
              {canManage ? '写操作遵循后端角色与确认流程' : '当前角色为只读访问'}
            </span>
            <span className="hidden sm:inline">处理中的文档每 6 秒自动刷新</span>
          </div>
        }
        bodyClassName="overflow-hidden"
      >
        <div className="flex h-full min-h-0">
          <section
            className={cn(
              'min-h-0 w-full shrink-0 flex-col border-line/80 md:w-[300px] md:border-r',
              selectedId ? 'hidden md:flex' : 'flex',
            )}
          >
            <div className="shrink-0 space-y-2 border-b border-line/80 bg-paper/50 px-3 py-3">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-muted" />
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="搜索文件名、路径或 ID"
                  className="h-9 w-full rounded-xl border border-line bg-paper pl-8 pr-8 text-[12px] text-ink outline-none transition-colors placeholder:text-[#9aa59f] focus:border-brand-300"
                  aria-label="搜索文档"
                />
                {query && (
                  <button
                    type="button"
                    onClick={() => setQuery('')}
                    aria-label="清空搜索"
                    className="absolute right-1.5 top-1/2 flex size-6 -translate-y-1/2 items-center justify-center rounded-md text-ink-muted hover:bg-ink/5"
                  >
                    <X className="size-3" />
                  </button>
                )}
              </div>
              <div className="flex flex-wrap gap-1">
                {FILTERS.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setFilter(item.id)}
                    className={cn(
                      'rounded-lg px-2 py-1 text-[10px] font-medium transition-colors',
                      filter === item.id
                        ? 'bg-brand-600 text-white'
                        : 'text-ink-muted hover:bg-[#eef2ec] hover:text-ink',
                    )}
                  >
                    {item.label}
                    <span
                      className={cn(
                        'ml-1 tabular-nums',
                        filter === item.id ? 'text-white/70' : 'text-ink-muted/70',
                      )}
                    >
                      {counts[item.id]}
                    </span>
                  </button>
                ))}
              </div>
            </div>

            <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto p-2">
              {loading ? (
                <div className="space-y-2 p-1">
                  {[0, 1, 2, 3, 4].map((index) => (
                    <div key={index} className="rounded-xl border border-line bg-paper p-3">
                      <Skeleton className="h-3 w-4/5" />
                      <Skeleton className="mt-2 h-2.5 w-3/5" />
                      <Skeleton className="mt-2 h-2 w-2/5" />
                    </div>
                  ))}
                </div>
              ) : error ? (
                <div className="p-3">
                  <div className="rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] p-3 text-[11px] text-[#8e352b]">
                    <p className="font-medium">文档列表加载失败</p>
                    <p className="mt-1 leading-relaxed">{error}</p>
                    <Button
                      size="sm"
                      variant="outline"
                      className="mt-2"
                      onClick={() => void load('initial')}
                    >
                      重试
                    </Button>
                  </div>
                </div>
              ) : filtered.length === 0 ? (
                <EmptyState
                  compact
                  icon={Inbox}
                  title={documents.length === 0 ? '知识库还没有文档' : '没有匹配的文档'}
                  description={
                    documents.length === 0
                      ? canManage
                        ? '上传第一份 SOP，解析完成后即可用于问答。'
                        : '请联系运营编辑上传门店制度文档。'
                      : '尝试调整搜索词或切换状态筛选。'
                  }
                  action={
                    canManage && documents.length === 0 ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        leftIcon={<Upload className="size-3.5" />}
                        onClick={() => setUploadOpen(true)}
                      >
                        上传文档
                      </Button>
                    ) : undefined
                  }
                />
              ) : (
                <div className="space-y-1">
                  {filtered.map((document) => {
                    const meta = documentStatusMeta(document.status)
                    const active = document.document_id === selectedId
                    return (
                      <button
                        key={document.document_id}
                        type="button"
                        onClick={() => setSelectedId(document.document_id)}
                        className={cn(
                          'relative w-full rounded-xl border px-3 py-2.5 text-left transition-colors',
                          active
                            ? 'border-brand-200 bg-brand-50/60'
                            : 'border-transparent hover:border-line hover:bg-paper',
                        )}
                      >
                        {active && (
                          <span className="absolute left-0 top-1/2 h-6 w-[2.5px] -translate-y-1/2 rounded-r-full bg-brand-600" />
                        )}
                        <div className="flex items-start gap-2">
                          <span
                            className={cn(
                              'mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg',
                              active ? 'bg-brand-600 text-white' : 'bg-[#eef2ec] text-brand-500',
                            )}
                          >
                            <FileText className="size-3.5" strokeWidth={1.8} />
                          </span>
                          <div className="min-w-0 flex-1">
                            <p className="line-clamp-2 text-[11.5px] font-medium leading-snug text-ink">
                              {document.filename}
                            </p>
                            <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                              <Badge tone={meta.tone} className="px-1.5 py-0 text-[8.5px]">
                                {meta.label}
                              </Badge>
                              {document.version && (
                                <span className="text-[8.5px] text-ink-muted">
                                  {document.version}
                                </span>
                              )}
                              <span className="text-[8.5px] text-ink-muted">
                                {document.total_chunks} Chunk
                              </span>
                            </div>
                            {document.status === 'failed' && document.error_message && (
                              <p className="mt-1 line-clamp-1 text-[8.5px] text-[#a33f34]">
                                {document.error_message}
                              </p>
                            )}
                          </div>
                        </div>
                      </button>
                    )
                  })}
                </div>
              )}
            </div>
          </section>

          <section
            className={cn(
              'min-h-0 min-w-0 flex-1 flex-col',
              selectedId ? 'flex' : 'hidden md:flex',
            )}
          >
            {selectedDocument ? (
              <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-4 py-4 sm:px-5">
                <button
                  type="button"
                  onClick={() => setSelectedId(null)}
                  className="mb-3 inline-flex items-center gap-1 text-[11px] text-ink-muted hover:text-ink md:hidden"
                >
                  <ArrowLeft className="size-3.5" />
                  返回列表
                </button>

                <div className="flex items-start gap-3">
                  <span className="flex size-11 shrink-0 items-center justify-center rounded-xl border border-line bg-brand-50 text-brand-600">
                    <FileText className="size-5" strokeWidth={1.7} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {statusMeta && (
                        <Badge tone={statusMeta.tone} dot>
                          {statusMeta.label}
                        </Badge>
                      )}
                      {selectedDocument.version ? (
                        <Badge tone="apricot">版本 {selectedDocument.version}</Badge>
                      ) : (
                        <Badge tone="gray">版本未提供</Badge>
                      )}
                      {selectedDocument.access === 'owner' && (
                        <Badge tone="brand">我创建的</Badge>
                      )}
                      {selectedDocument.access === 'shared' && (
                        <Badge tone="blue">共享给我</Badge>
                      )}
                      {selectedDocument.access === 'admin' && (
                        <Badge tone="apricot">管理员视图</Badge>
                      )}
                    </div>
                    <h3 className="mt-1.5 break-words text-[16px] font-semibold leading-snug text-ink">
                      {documentTitle(selectedDocument.filename)}
                    </h3>
                    <p className="mt-1 break-all font-mono text-[9.5px] leading-relaxed text-ink-muted">
                      {selectedDocument.file_path ?? '文件路径由后端隐藏'}
                    </p>
                  </div>
                </div>

                <div className="mt-4 flex flex-wrap items-center gap-2">
                  {canManage && (selectedDocument.can_delete ?? true) ? (
                    <Button
                      size="sm"
                      variant="danger-soft"
                      leftIcon={<Trash2 className="size-3.5" />}
                      disabled={!canDeleteSelected}
                      onClick={() => onRequestDelete(selectedDocument)}
                      title={
                        canDeleteSelected
                          ? '申请删除需要二次确认'
                          : '仅已入库或删除中的文档可申请删除'
                      }
                    >
                      申请删除
                    </Button>
                  ) : (
                    <Badge tone="gray" className="px-2 py-1">
                      <LockKeyhole className="size-3" />
                      只读角色
                    </Badge>
                  )}
                  {canShareSelected && (
                    <Button
                      size="sm"
                      variant="outline"
                      leftIcon={<Share2 className="size-3.5" />}
                      onClick={() => setShareDocument(selectedDocument)}
                    >
                      共享设置
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="outline"
                    leftIcon={<RefreshCw className="size-3.5" />}
                    onClick={() => void load('refresh')}
                  >
                    刷新状态
                  </Button>
                  <span className="text-[9.5px] text-ink-muted">
                    更新于 {formatRelativeTime(selectedDocument.updated_at)}
                  </span>
                </div>

                {selectedDocument.status === 'failed' && selectedDocument.error_message && (
                  <div className="mt-3 flex items-start gap-2 rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] px-3 py-2.5">
                    <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-[#b4453a]" />
                    <div>
                      <p className="text-[11px] font-medium text-[#8e352b]">解析失败</p>
                      <p className="mt-0.5 text-[10.5px] leading-relaxed text-[#8a5a52]">
                        {selectedDocument.error_message}
                      </p>
                    </div>
                  </div>
                )}

                <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <MetaItem
                    icon={HardDrive}
                    label="文件大小"
                    value={formatFileSize(selectedDocument.file_size)}
                  />
                  <MetaItem
                    icon={Layers3}
                    label="Chunk 数量"
                    value={String(selectedDocument.total_chunks)}
                  />
                  <MetaItem
                    icon={Clock3}
                    label="更新时间"
                    value={formatDateTime(selectedDocument.updated_at)}
                  />
                  <MetaItem
                    icon={Hash}
                    label="文档 ID"
                    value={`${selectedDocument.document_id.slice(0, 10)}…`}
                  />
                </div>

                <div className="mt-3 rounded-xl border border-line bg-paper px-3 py-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <p className="flex items-center gap-1.5 text-[10.5px] font-medium text-ink-soft">
                      <Layers3 className="size-3.5 text-brand-500" />
                      文档片段
                    </p>
                    <span className="text-[9.5px] text-ink-muted">
                      {chunksLoading
                        ? '加载中…'
                        : `展示 ${Math.min(chunks.length, showAllChunks ? 20 : 3)} / ${chunks.length}`}
                    </span>
                  </div>

                  {chunksLoading ? (
                    <div className="mt-2.5 space-y-2">
                      <Skeleton className="h-14 w-full rounded-lg" />
                      <Skeleton className="h-14 w-full rounded-lg" />
                    </div>
                  ) : chunksError ? (
                    <p className="mt-2 rounded-lg border border-[#f0dfc5] bg-[#fdf8ee] px-2.5 py-2 text-[10px] text-[#8f6a33]">
                      {chunksError}
                    </p>
                  ) : chunks.length === 0 ? (
                    <p className="mt-2 text-[10.5px] text-ink-muted">
                      {selectedDocument.status === 'indexed'
                        ? '当前索引中没有该文档的片段。'
                        : '文档完成入库后即可查看切分片段。'}
                    </p>
                  ) : (
                    <>
                      <div className="mt-2.5 space-y-2">
                        {chunks.slice(0, showAllChunks ? 20 : 3).map((chunk) => {
                          const page = chunk.metadata?.page_number
                          return (
                            <div
                              key={chunk.chunk_id}
                              className="rounded-lg border border-line/80 bg-[#fbfcf9] px-3 py-2"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-mono text-[9px] text-ink-muted">
                                  {chunk.chunk_id.slice(-12)}
                                </span>
                                <span className="text-[9px] text-ink-muted">
                                  {typeof page === 'number' ? `第 ${page} 页` : '页码未知'}
                                </span>
                              </div>
                              <p className="mt-1 line-clamp-3 whitespace-pre-wrap text-[10.5px] leading-relaxed text-ink-soft">
                                {chunk.content}
                              </p>
                            </div>
                          )
                        })}
                      </div>
                      {chunks.length > 3 && (
                        <button
                          type="button"
                          onClick={() => setShowAllChunks((value) => !value)}
                          className="mt-2 text-[10px] font-medium text-brand-600 hover:underline"
                        >
                          {showAllChunks ? '收起片段' : `展开更多片段（共 ${chunks.length} 个）`}
                        </button>
                      )}
                    </>
                  )}
                </div>

                <div className="mt-3 flex items-start gap-1.5 rounded-xl border border-dashed border-line bg-[#fafbf8] px-3 py-2">
                  <ShieldAlert className="mt-0.5 size-3.5 shrink-0 text-apricot-deep" />
                  <p className="text-[9.5px] leading-relaxed text-ink-muted">
                    删除采用“申请 → 预览 → 用户确认”的受控流程。只有你主动点击确认后，
                    后端才会执行删除并写入审计。
                  </p>
                </div>
              </div>
            ) : (
              <div className="flex h-full items-center justify-center">
                <EmptyState
                  icon={FileText}
                  title="选择一份文档"
                  description="查看文档状态、Chunk 片段与可执行的受控操作。"
                  className="py-10"
                />
              </div>
            )}
          </section>
        </div>
      </Drawer>

      <UploadDialog
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        backend={backend}
        mode={backend.mode}
        onUploaded={handleUploaded}
      />

      <DocumentShareDialog
        open={Boolean(shareDocument)}
        document={shareDocument}
        backend={backend}
        onClose={() => setShareDocument(null)}
      />
    </>
  )
}

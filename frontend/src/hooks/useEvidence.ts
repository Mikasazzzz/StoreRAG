import { useEffect, useRef, useState } from 'react'
import { describeError } from '@/lib/http'
import { basename, documentTitle } from '@/lib/format'
import type { ChatSource, DocumentChunk, DocumentItem } from '@/types/api'
import type { WorkspaceBackend } from '@/types/workspace'

export interface EvidenceItem {
  key: string
  index: number
  documentId: string | null
  chunkId: string | null
  title: string
  version?: string | null
  sourcePath: string
  pageNumber: number | null
  snippet: string
  fullContent: string
  loading: boolean
  error?: string
  document?: DocumentItem | null
  chunk?: DocumentChunk | null
  scores: {
    dense: number | null
    bm25: number | null
    rrf: number | null
    rerank: number | null
  }
}

export function evidenceKey(source: ChatSource, index: number): string {
  const doc = source.document_id ?? 'unknown'
  const chunk = source.chunk_id ?? source.source ?? 'chunk'
  return `${index}:${doc}:${chunk}`
}

function fallbackTitle(source: ChatSource): string {
  if (source.filename) return documentTitle(source.filename)
  if (source.source) return documentTitle(basename(source.source))
  return '未命名文档'
}

function buildItem(source: ChatSource, index: number): EvidenceItem {
  const content = source.content ?? ''
  const sourcePath = source.source ? basename(source.source) : '来源信息未提供'
  return {
    key: evidenceKey(source, index),
    index,
    documentId: source.document_id,
    chunkId: source.chunk_id,
    title: fallbackTitle(source),
    version: source.version ?? null,
    sourcePath,
    pageNumber: source.page_number,
    snippet: content,
    fullContent: content,
    loading: !content && Boolean(source.document_id),
    error: source.document_id ? undefined : '引用缺少文档标识，无法加载片段',
    scores: {
      dense: source.dense_score,
      bm25: source.bm25_score,
      rrf: source.rrf_score,
      rerank: source.rerank_score,
    },
  }
}

/**
 * 将聊天响应里的引用补齐为可展示的证据：
 * 聊天接口不返回片段正文，因此真实模式按 document_id 拉取 Chunk 详情。
 */
export function useEvidence(
  sources: ChatSource[] | undefined,
  backend: WorkspaceBackend,
) {
  const [items, setItems] = useState<EvidenceItem[]>([])
  const docCache = useRef(new Map<string, Promise<DocumentItem | null>>())
  const chunkCache = useRef(new Map<string, ReturnType<WorkspaceBackend['documents']['chunks']>>())

  useEffect(() => {
    docCache.current.clear()
    chunkCache.current.clear()
  }, [backend])

  useEffect(() => {
    if (!sources || sources.length === 0) {
      setItems([])
      return
    }

    let alive = true
    const initial = sources.map(buildItem)
    setItems(initial)

    const getDocument = (documentId: string): Promise<DocumentItem | null> => {
      const cached = docCache.current.get(documentId)
      if (cached) return cached
      const request = backend.documents.get(documentId).catch(() => null)
      docCache.current.set(documentId, request)
      return request
    }

    const getChunks = (documentId: string) => {
      const cached = chunkCache.current.get(documentId)
      if (cached) return cached
      const request = backend.documents.chunks(documentId)
      chunkCache.current.set(documentId, request)
      return request
    }

    const getChunksSafely = (
      documentId: string,
    ): Promise<Awaited<ReturnType<WorkspaceBackend['documents']['chunks']>> | Error> =>
      getChunks(documentId).catch((error: unknown) =>
        error instanceof Error ? error : new Error(String(error)),
      )

    const update = (index: number, patch: Partial<EvidenceItem>) => {
      if (!alive) return
      setItems((prev) =>
        prev.map((item) =>
          item.index === index ? { ...item, ...patch } : item,
        ),
      )
    }

    sources.forEach((source, index) => {
      if (!source.document_id) return

      const documentId = source.document_id
      const hasContent = Boolean(source.content)
      const chunksPromise = hasContent
        ? Promise.resolve(null)
        : getChunksSafely(documentId)

      Promise.all([
        getDocument(documentId).catch(() => null),
        chunksPromise,
      ])
        .then(([document, chunksResult]) => {
          if (!alive) return

          const basePatch: Partial<EvidenceItem> = {
            document,
            title: document ? documentTitle(document.filename) : fallbackTitle(source),
            version: document?.version ?? source.version,
            sourcePath: document
              ? document.filename
              : source.source
                ? basename(source.source)
                : '来源信息未提供',
          }

          if (hasContent) {
            update(index, basePatch)
            return
          }

          if (chunksResult instanceof Error) {
            update(index, {
              ...basePatch,
              loading: false,
              error: `片段加载失败：${describeError(chunksResult)}`,
            })
            return
          }

          const chunk =
            chunksResult?.chunks.find((entry) => entry.chunk_id === source.chunk_id) ??
            null
          const content = chunk?.content ?? source.content ?? ''
          const page = chunk?.metadata?.page_number

          update(index, {
            ...basePatch,
            loading: false,
            chunk,
            pageNumber:
              typeof page === 'number' && Number.isFinite(page)
                ? page
                : source.page_number,
            snippet: content,
            fullContent: content,
            error:
              chunk || source.content
                ? undefined
                : '文档中未找到对应片段，可能已更新或重建索引',
          })
        })
        .catch((error: unknown) => {
          update(index, {
            loading: false,
            error: `片段加载失败：${describeError(error)}`,
          })
        })
    })

    return () => {
      alive = false
    }
  }, [backend, sources])

  const isLoading = items.some((item) => item.loading)

  return { items, isLoading }
}

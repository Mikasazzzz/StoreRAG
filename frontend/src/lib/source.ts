import { basename, documentTitle } from '@/lib/format'
import type { ChatSource } from '@/types/api'

export function sourceTitle(source: ChatSource): string {
  if (source.filename) return documentTitle(source.filename)
  if (source.source) return documentTitle(basename(source.source))
  if (source.document_id) return `文档 ${source.document_id.slice(0, 6)}`
  return '未命名来源'
}

export function sourceLocation(source: ChatSource): string {
  const page = source.page_number
  return page ? `第 ${page} 页` : '页码未提供'
}

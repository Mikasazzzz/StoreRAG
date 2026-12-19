import { ROLE_META } from '@/config/roles'
import type { DocumentStatus, Role } from '@/types/api'

export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms)) return '—'
  if (ms < 1000) return `${Math.round(ms)} 毫秒`
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} 秒`
}

export function formatCountdown(ms: number): string {
  const safe = Math.max(0, Math.floor(ms / 1000))
  const minutes = Math.floor(safe / 60)
  const seconds = safe % 60
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date)
}

export function formatClock(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date)
}

export function formatRelativeTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  const diff = Date.now() - date.getTime()
  if (diff < 45_000) return '刚刚'
  if (diff < 60 * 60_000) return `${Math.max(1, Math.round(diff / 60_000))} 分钟前`
  if (diff < 24 * 60 * 60_000) return `${Math.round(diff / (60 * 60_000))} 小时前`
  if (diff < 7 * 24 * 60 * 60_000) return `${Math.round(diff / (24 * 60 * 60_000))} 天前`
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
  }).format(date)
}

export function basename(path: string | null | undefined): string {
  if (!path) return ''
  const normalized = path.replace(/\\/g, '/')
  return normalized.slice(normalized.lastIndexOf('/') + 1)
}

export function documentTitle(filename: string): string {
  const name = basename(filename)
  const dot = name.lastIndexOf('.')
  return dot > 0 ? name.slice(0, dot) : name
}

export function shortId(id: string | null | undefined, length = 8): string {
  if (!id) return '—'
  return id.length <= length ? id : `${id.slice(0, length)}…`
}

export function roleLabel(role: Role): string {
  return ROLE_META[role].label
}

export function greetingByHour(date = new Date()): string {
  const hour = date.getHours()
  if (hour < 6) return '夜深了'
  if (hour < 12) return '早上好'
  if (hour < 14) return '中午好'
  if (hour < 18) return '下午好'
  return '晚上好'
}

export const DOCUMENT_STATUS_META: Record<
  string,
  { label: string; tone: 'green' | 'amber' | 'blue' | 'red' | 'gray'; description: string }
> = {
  pending: { label: '待处理', tone: 'gray', description: '已上传，等待后台解析' },
  processing: { label: '解析中', tone: 'blue', description: '正在切分并写入向量索引' },
  indexed: { label: '已入库', tone: 'green', description: '可用于问答检索' },
  failed: { label: '处理失败', tone: 'red', description: '解析或索引失败' },
  deleting: { label: '删除中', tone: 'amber', description: '删除流程正在执行' },
  deleted: { label: '已删除', tone: 'gray', description: '已从知识库移除' },
}

export function documentStatusMeta(status: DocumentStatus | string): {
  label: string
  tone: 'green' | 'amber' | 'blue' | 'red' | 'gray'
  description: string
} {
  return DOCUMENT_STATUS_META[status] ?? {
    label: status || '未知',
    tone: 'gray',
    description: '未知状态',
  }
}
